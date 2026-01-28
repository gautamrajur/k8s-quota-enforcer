from datetime import datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


class Environment(str, Enum):
    DEV = "dev"
    STAGING = "staging"
    PROD = "prod"


class QuotaSpec(BaseModel):
    cpu: str
    memory: str
    pods: str


class LimitSpec(BaseModel):
    container_default_cpu: str
    container_default_memory: str
    container_max_cpu: str
    container_max_memory: str


class NamespaceTemplate(BaseModel):
    quota: QuotaSpec
    limits: LimitSpec


class NamespaceCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=63, pattern=r"^[a-z0-9]([-a-z0-9]*[a-z0-9])?$")
    team: str = Field(min_length=1)
    environment: Environment = Environment.DEV
    template: Optional[str] = None


class ResourceUsage(BaseModel):
    cpu_used: str
    cpu_limit: str
    cpu_percent: float
    memory_used: str
    memory_limit: str
    memory_percent: float
    pods_used: int
    pods_limit: int
    pods_percent: float


class NamespaceInfo(BaseModel):
    name: str
    team: str
    environment: str
    created_at: Optional[datetime] = None
    quota: Optional[QuotaSpec] = None
    limits: Optional[LimitSpec] = None
    usage: Optional[ResourceUsage] = None
    status: str = "Active"


class NamespaceListResponse(BaseModel):
    namespaces: list[NamespaceInfo]
    total: int


class HealthResponse(BaseModel):
    status: str
    kubernetes_connected: bool
    database_connected: bool
    version: str


class ErrorResponse(BaseModel):
    error: str
    detail: Optional[str] = None
