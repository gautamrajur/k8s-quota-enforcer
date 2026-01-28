import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from fastapi.testclient import TestClient

from app.main import app
from app.models import Environment, NamespaceCreateRequest, NamespaceInfo


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture
def mock_k8s():
    with patch("app.main.k8s_service") as mock:
        mock.is_connected = True
        mock._templates = {
            "dev": {
                "quota": {"cpu": "4", "memory": "8Gi", "pods": "20"},
                "limits": {
                    "container_default_cpu": "500m",
                    "container_default_memory": "512Mi",
                    "container_max_cpu": "2",
                    "container_max_memory": "4Gi"
                }
            }
        }
        yield mock


class TestHealth:
    def test_returns_status(self, client, mock_k8s):
        resp = client.get("/health")
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "healthy"
        assert "kubernetes_connected" in data
        assert "version" in data

    def test_reflects_k8s_state(self, client, mock_k8s):
        mock_k8s.is_connected = False
        resp = client.get("/health")
        assert resp.json()["kubernetes_connected"] is False


class TestNamespaces:
    def test_create_success(self, client, mock_k8s):
        mock_k8s.create_namespace = AsyncMock(return_value=NamespaceInfo(
            name="test-ns", team="platform", environment="dev", status="Active"
        ))

        resp = client.post("/namespaces", json={"name": "test-ns", "team": "platform", "environment": "dev"})
        assert resp.status_code == 201
        assert resp.json()["name"] == "test-ns"

    def test_create_invalid_name(self, client, mock_k8s):
        resp = client.post("/namespaces", json={"name": "INVALID", "team": "platform", "environment": "dev"})
        assert resp.status_code == 422

    def test_create_missing_team(self, client, mock_k8s):
        resp = client.post("/namespaces", json={"name": "test-ns", "environment": "dev"})
        assert resp.status_code == 422

    def test_list_empty(self, client, mock_k8s):
        mock_k8s.list_namespaces = AsyncMock(return_value=[])
        resp = client.get("/namespaces")
        assert resp.status_code == 200
        assert resp.json()["total"] == 0

    def test_list_with_results(self, client, mock_k8s):
        mock_k8s.list_namespaces = AsyncMock(return_value=[
            NamespaceInfo(name="ns1", team="t1", environment="dev", status="Active"),
            NamespaceInfo(name="ns2", team="t2", environment="prod", status="Active"),
        ])
        resp = client.get("/namespaces")
        assert len(resp.json()["namespaces"]) == 2

    def test_get_success(self, client, mock_k8s):
        mock_k8s.get_namespace = AsyncMock(return_value=NamespaceInfo(
            name="test-ns", team="platform", environment="dev", status="Active"
        ))
        resp = client.get("/namespaces/test-ns")
        assert resp.status_code == 200
        assert resp.json()["name"] == "test-ns"

    def test_get_not_found(self, client, mock_k8s):
        from app.k8s_service import K8sServiceError
        mock_k8s.get_namespace = AsyncMock(side_effect=K8sServiceError("Namespace 'x' not found"))
        resp = client.get("/namespaces/x")
        assert resp.status_code == 404

    def test_delete_success(self, client, mock_k8s):
        mock_k8s.delete_namespace = AsyncMock(return_value=None)
        resp = client.delete("/namespaces/test-ns")
        assert resp.status_code == 204

    def test_delete_not_found(self, client, mock_k8s):
        from app.k8s_service import K8sServiceError
        mock_k8s.delete_namespace = AsyncMock(side_effect=K8sServiceError("Namespace 'x' not found"))
        resp = client.delete("/namespaces/x")
        assert resp.status_code == 404


class TestTemplates:
    def test_list(self, client, mock_k8s):
        resp = client.get("/templates")
        assert resp.status_code == 200
        assert "dev" in resp.json()["templates"]

    def test_get_success(self, client, mock_k8s):
        mock_k8s.get_template = MagicMock(return_value={
            "quota": {"cpu": "4", "memory": "8Gi", "pods": "20"},
            "limits": {"container_default_cpu": "500m", "container_default_memory": "512Mi",
                       "container_max_cpu": "2", "container_max_memory": "4Gi"}
        })
        resp = client.get("/templates/dev")
        assert resp.status_code == 200
        assert resp.json()["name"] == "dev"

    def test_get_not_found(self, client, mock_k8s):
        from app.k8s_service import K8sServiceError
        mock_k8s.get_template = MagicMock(side_effect=K8sServiceError("Template 'x' not found"))
        resp = client.get("/templates/x")
        assert resp.status_code == 404


class TestModels:
    def test_valid_request(self):
        req = NamespaceCreateRequest(name="valid-name", team="platform", environment=Environment.DEV)
        assert req.name == "valid-name"

    def test_invalid_uppercase(self):
        with pytest.raises(ValueError):
            NamespaceCreateRequest(name="Invalid", team="t", environment=Environment.DEV)

    def test_invalid_starts_with_dash(self):
        with pytest.raises(ValueError):
            NamespaceCreateRequest(name="-invalid", team="t", environment=Environment.DEV)

    def test_invalid_underscore(self):
        with pytest.raises(ValueError):
            NamespaceCreateRequest(name="test_name", team="t", environment=Environment.DEV)
