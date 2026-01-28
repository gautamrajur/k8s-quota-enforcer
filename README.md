# K8s Quota Enforcer

Kubernetes namespace provisioning with automatic resource quotas, Kyverno policy enforcement, and Prometheus/Grafana monitoring.

## Quick Start

```bash
# Setup (creates Kind cluster with monitoring stack)
./setup.sh

# Or run locally
pip install -r requirements.txt
uvicorn app.main:app --reload
```

## API

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/health` | GET | Health check |
| `/namespaces` | GET/POST | List or create namespaces |
| `/namespaces/{name}` | GET/DELETE | Get details or delete |
| `/templates` | GET | List quota templates |

```bash
# Create namespace with quotas
curl -X POST http://localhost:8000/namespaces \
  -H "Content-Type: application/json" \
  -d '{"name": "team-dev", "team": "platform", "environment": "dev"}'
```

## CLI

```bash
python cli.py create -n team-dev -t platform -T dev
python cli.py list
python cli.py status team-dev
python cli.py delete team-dev
```

## Templates

| Template | CPU | Memory | Pods |
|----------|-----|--------|------|
| dev | 4 | 8Gi | 20 |
| staging | 8 | 16Gi | 40 |
| prod | 12 | 24Gi | 60 |

## Kyverno Policies

- **require-limits.yaml** - Blocks pods without CPU/memory limits
- **block-privileged.yaml** - Blocks privileged containers and host access

## Monitoring

- Prometheus alerts at 85% (warning) and 95% (critical) quota usage
- Grafana dashboard with quota utilization charts

Access Grafana at `http://localhost:30000` (admin/admin)

## Project Structure

```
├── app/                 # FastAPI application
├── cli.py              # CLI tool
├── templates/          # Quota templates (dev/staging/prod)
├── policies/           # Kyverno policies
├── monitoring/         # Prometheus alerts + Grafana dashboard
├── deploy/             # K8s manifests
├── setup.sh            # Cluster setup script
└── demo.sh             # Interactive demo
```

## Testing

```bash
pytest tests/ -v
```
