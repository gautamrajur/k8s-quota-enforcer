import logging
import sys
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from pythonjsonlogger.json import JsonFormatter

from app.k8s_service import K8sService, K8sServiceError
from app.models import (
    ErrorResponse,
    HealthResponse,
    NamespaceCreateRequest,
    NamespaceInfo,
    NamespaceListResponse,
)

logger = logging.getLogger()
handler = logging.StreamHandler(sys.stdout)
handler.setFormatter(JsonFormatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
logger.addHandler(handler)
logger.setLevel(logging.INFO)

VERSION = "1.0.0"
k8s_service: K8sService = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global k8s_service
    logger.info("Starting K8s Quota Enforcer")
    k8s_service = K8sService(templates_dir="templates")

    if k8s_service.connect():
        logger.info("Connected to Kubernetes")
    else:
        logger.warning("K8s connection failed - running in degraded mode")

    yield
    logger.info("Shutting down")


app = FastAPI(
    title="K8s Quota Enforcer",
    description="Namespace provisioning with automatic resource quotas",
    version=VERSION,
    lifespan=lifespan,
    responses={400: {"model": ErrorResponse}, 404: {"model": ErrorResponse}, 500: {"model": ErrorResponse}}
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health", response_model=HealthResponse, tags=["Health"])
async def health_check():
    return HealthResponse(
        status="healthy",
        kubernetes_connected=k8s_service.is_connected if k8s_service else False,
        database_connected=True,
        version=VERSION
    )


@app.post("/namespaces", response_model=NamespaceInfo, status_code=status.HTTP_201_CREATED, tags=["Namespaces"])
async def create_namespace(request: NamespaceCreateRequest):
    try:
        namespace = await k8s_service.create_namespace(request)
        logger.info(f"Created namespace: {request.name}")
        return namespace
    except K8sServiceError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    except Exception as e:
        logger.exception(f"Unexpected error: {e}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Internal server error")


@app.get("/namespaces", response_model=NamespaceListResponse, tags=["Namespaces"])
async def list_namespaces():
    try:
        namespaces = await k8s_service.list_namespaces()
        return NamespaceListResponse(namespaces=namespaces, total=len(namespaces))
    except K8sServiceError as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))


@app.get("/namespaces/{name}", response_model=NamespaceInfo, tags=["Namespaces"])
async def get_namespace(name: str):
    try:
        return await k8s_service.get_namespace(name)
    except K8sServiceError as e:
        status_code = status.HTTP_404_NOT_FOUND if "not found" in str(e).lower() else status.HTTP_400_BAD_REQUEST
        raise HTTPException(status_code=status_code, detail=str(e))


@app.delete("/namespaces/{name}", status_code=status.HTTP_204_NO_CONTENT, tags=["Namespaces"])
async def delete_namespace(name: str):
    try:
        await k8s_service.delete_namespace(name)
    except K8sServiceError as e:
        status_code = status.HTTP_404_NOT_FOUND if "not found" in str(e).lower() else status.HTTP_400_BAD_REQUEST
        raise HTTPException(status_code=status_code, detail=str(e))


@app.get("/templates", tags=["Templates"])
async def list_templates():
    return {"templates": list(k8s_service._templates.keys()), "default": "dev"}


@app.get("/templates/{name}", tags=["Templates"])
async def get_template(name: str):
    try:
        template = k8s_service.get_template(name)
        return {"name": name, **template}
    except K8sServiceError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
