import logging
from pathlib import Path
from typing import Optional

import yaml
from kubernetes import client, config
from kubernetes.client.exceptions import ApiException

from app.models import (
    LimitSpec,
    NamespaceCreateRequest,
    NamespaceInfo,
    QuotaSpec,
    ResourceUsage,
)

logger = logging.getLogger(__name__)


class K8sServiceError(Exception):
    pass


class K8sService:
    def __init__(self, templates_dir: str = "templates"):
        self.templates_dir = Path(templates_dir)
        self._core_api: Optional[client.CoreV1Api] = None
        self._connected = False
        self._templates: dict = {}
        self._load_templates()

    def _load_templates(self) -> None:
        for template_file in self.templates_dir.glob("*.yaml"):
            template_name = template_file.stem
            try:
                with open(template_file) as f:
                    self._templates[template_name] = yaml.safe_load(f)
                logger.info(f"Loaded template: {template_name}")
            except Exception as e:
                logger.error(f"Failed to load template {template_file}: {e}")

    def connect(self) -> bool:
        try:
            try:
                config.load_incluster_config()
                logger.info("Using in-cluster config")
            except config.ConfigException:
                config.load_kube_config()
                logger.info("Using kubeconfig")

            self._core_api = client.CoreV1Api()
            self._core_api.list_namespace(limit=1)
            self._connected = True
            return True
        except Exception as e:
            logger.error(f"K8s connection failed: {e}")
            self._connected = False
            return False

    @property
    def is_connected(self) -> bool:
        return self._connected

    def get_template(self, name: str) -> dict:
        if name not in self._templates:
            raise K8sServiceError(f"Template '{name}' not found. Available: {list(self._templates.keys())}")
        return self._templates[name]

    async def create_namespace(self, request: NamespaceCreateRequest) -> NamespaceInfo:
        if not self._connected:
            raise K8sServiceError("Not connected to Kubernetes")

        template_name = request.template or request.environment.value
        template = self.get_template(template_name)

        try:
            namespace = client.V1Namespace(
                metadata=client.V1ObjectMeta(
                    name=request.name,
                    labels={
                        "managed-by": "quota-enforcer",
                        "team": request.team,
                        "environment": request.environment.value,
                    }
                )
            )
            self._core_api.create_namespace(namespace)
            logger.info(f"Created namespace: {request.name}")

            quota_spec = template["quota"]
            resource_quota = client.V1ResourceQuota(
                metadata=client.V1ObjectMeta(name=f"{request.name}-quota", namespace=request.name),
                spec=client.V1ResourceQuotaSpec(
                    hard={
                        "requests.cpu": quota_spec["cpu"],
                        "requests.memory": quota_spec["memory"],
                        "limits.cpu": quota_spec["cpu"],
                        "limits.memory": quota_spec["memory"],
                        "pods": quota_spec["pods"],
                    }
                )
            )
            self._core_api.create_namespaced_resource_quota(namespace=request.name, body=resource_quota)

            limits_spec = template["limits"]
            limit_range = client.V1LimitRange(
                metadata=client.V1ObjectMeta(name=f"{request.name}-limits", namespace=request.name),
                spec=client.V1LimitRangeSpec(
                    limits=[
                        client.V1LimitRangeItem(
                            type="Container",
                            default={
                                "cpu": limits_spec["container_default_cpu"],
                                "memory": limits_spec["container_default_memory"],
                            },
                            default_request={
                                "cpu": limits_spec["container_default_cpu"],
                                "memory": limits_spec["container_default_memory"],
                            },
                            max={
                                "cpu": limits_spec["container_max_cpu"],
                                "memory": limits_spec["container_max_memory"],
                            }
                        )
                    ]
                )
            )
            self._core_api.create_namespaced_limit_range(namespace=request.name, body=limit_range)

            return NamespaceInfo(
                name=request.name,
                team=request.team,
                environment=request.environment.value,
                quota=QuotaSpec(**quota_spec),
                limits=LimitSpec(**limits_spec),
                status="Active"
            )

        except ApiException as e:
            if e.status == 409:
                raise K8sServiceError(f"Namespace '{request.name}' already exists")
            raise K8sServiceError(f"Failed to create namespace: {e.reason}")
        except Exception as e:
            logger.error(f"Error creating namespace: {e}")
            await self._cleanup_namespace(request.name)
            raise K8sServiceError(f"Failed to create namespace: {str(e)}")

    async def _cleanup_namespace(self, name: str) -> None:
        try:
            self._core_api.delete_namespace(name)
        except ApiException:
            pass

    async def get_namespace(self, name: str) -> NamespaceInfo:
        if not self._connected:
            raise K8sServiceError("Not connected to Kubernetes")

        try:
            ns = self._core_api.read_namespace(name)
            labels = ns.metadata.labels or {}

            if labels.get("managed-by") != "quota-enforcer":
                raise K8sServiceError(f"Namespace '{name}' is not managed by quota-enforcer")

            quotas = self._core_api.list_namespaced_resource_quota(namespace=name)
            usage = None
            quota_spec = None

            if quotas.items:
                q = quotas.items[0]
                hard = q.status.hard or {}
                used = q.status.used or {}

                quota_spec = QuotaSpec(
                    cpu=hard.get("limits.cpu", "0"),
                    memory=hard.get("limits.memory", "0"),
                    pods=hard.get("pods", "0")
                )

                usage = ResourceUsage(
                    cpu_used=used.get("limits.cpu", "0"),
                    cpu_limit=hard.get("limits.cpu", "0"),
                    cpu_percent=self._calc_percent(used.get("limits.cpu", "0"), hard.get("limits.cpu", "0"), "cpu"),
                    memory_used=used.get("limits.memory", "0"),
                    memory_limit=hard.get("limits.memory", "0"),
                    memory_percent=self._calc_percent(used.get("limits.memory", "0"), hard.get("limits.memory", "0"), "memory"),
                    pods_used=int(used.get("pods", "0")),
                    pods_limit=int(hard.get("pods", "0")),
                    pods_percent=self._calc_percent(used.get("pods", "0"), hard.get("pods", "0"), "pods")
                )

            limit_ranges = self._core_api.list_namespaced_limit_range(namespace=name)
            limits_spec = None

            if limit_ranges.items:
                lr = limit_ranges.items[0]
                for limit in lr.spec.limits:
                    if limit.type == "Container":
                        limits_spec = LimitSpec(
                            container_default_cpu=limit.default.get("cpu", "0"),
                            container_default_memory=limit.default.get("memory", "0"),
                            container_max_cpu=limit.max.get("cpu", "0"),
                            container_max_memory=limit.max.get("memory", "0")
                        )
                        break

            return NamespaceInfo(
                name=name,
                team=labels.get("team", "unknown"),
                environment=labels.get("environment", "unknown"),
                created_at=ns.metadata.creation_timestamp,
                quota=quota_spec,
                limits=limits_spec,
                usage=usage,
                status=ns.status.phase
            )

        except ApiException as e:
            if e.status == 404:
                raise K8sServiceError(f"Namespace '{name}' not found")
            raise K8sServiceError(f"Failed to get namespace: {e.reason}")

    def _calc_percent(self, used: str, limit: str, resource_type: str) -> float:
        try:
            used_val = self._parse_resource(used, resource_type)
            limit_val = self._parse_resource(limit, resource_type)
            if limit_val == 0:
                return 0.0
            return round((used_val / limit_val) * 100, 2)
        except Exception:
            return 0.0

    def _parse_resource(self, value: str, resource_type: str) -> float:
        value = str(value).strip()
        if not value or value == "0":
            return 0.0

        if resource_type == "pods":
            return float(value)

        if resource_type == "cpu":
            if value.endswith("m"):
                return float(value[:-1]) / 1000
            return float(value)

        if resource_type == "memory":
            multipliers = {
                "Ki": 1024, "Mi": 1024**2, "Gi": 1024**3, "Ti": 1024**4,
                "K": 1000, "M": 1000**2, "G": 1000**3, "T": 1000**4,
            }
            for suffix, mult in multipliers.items():
                if value.endswith(suffix):
                    return float(value[:-len(suffix)]) * mult
            return float(value)

        return float(value)

    async def list_namespaces(self) -> list[NamespaceInfo]:
        if not self._connected:
            raise K8sServiceError("Not connected to Kubernetes")

        try:
            namespaces = self._core_api.list_namespace(label_selector="managed-by=quota-enforcer")
            return [
                NamespaceInfo(
                    name=ns.metadata.name,
                    team=(ns.metadata.labels or {}).get("team", "unknown"),
                    environment=(ns.metadata.labels or {}).get("environment", "unknown"),
                    created_at=ns.metadata.creation_timestamp,
                    status=ns.status.phase
                )
                for ns in namespaces.items
            ]
        except ApiException as e:
            raise K8sServiceError(f"Failed to list namespaces: {e.reason}")

    async def delete_namespace(self, name: str) -> None:
        if not self._connected:
            raise K8sServiceError("Not connected to Kubernetes")

        try:
            ns = self._core_api.read_namespace(name)
            labels = ns.metadata.labels or {}

            if labels.get("managed-by") != "quota-enforcer":
                raise K8sServiceError(f"Namespace '{name}' is not managed by quota-enforcer")

            self._core_api.delete_namespace(name)
            logger.info(f"Deleted namespace: {name}")

        except ApiException as e:
            if e.status == 404:
                raise K8sServiceError(f"Namespace '{name}' not found")
            raise K8sServiceError(f"Failed to delete namespace: {e.reason}")
