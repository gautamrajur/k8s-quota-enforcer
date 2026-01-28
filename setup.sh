#!/bin/bash
# Setup script for K8s Quota Enforcer
# Creates a local Kind cluster with all required components

set -e

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

CLUSTER_NAME="quota-enforcer-demo"

echo_info() {
    echo -e "${GREEN}[INFO]${NC} $1"
}

echo_warn() {
    echo -e "${YELLOW}[WARN]${NC} $1"
}

echo_error() {
    echo -e "${RED}[ERROR]${NC} $1"
}

# Check prerequisites
check_prerequisites() {
    echo_info "Checking prerequisites..."

    local missing=()

    command -v docker >/dev/null 2>&1 || missing+=("docker")
    command -v kind >/dev/null 2>&1 || missing+=("kind")
    command -v kubectl >/dev/null 2>&1 || missing+=("kubectl")
    command -v helm >/dev/null 2>&1 || missing+=("helm")

    if [ ${#missing[@]} -ne 0 ]; then
        echo_error "Missing required tools: ${missing[*]}"
        echo "Please install them before running this script."
        echo ""
        echo "Installation guides:"
        echo "  - Docker: https://docs.docker.com/get-docker/"
        echo "  - Kind: https://kind.sigs.k8s.io/docs/user/quick-start/#installation"
        echo "  - kubectl: https://kubernetes.io/docs/tasks/tools/"
        echo "  - Helm: https://helm.sh/docs/intro/install/"
        exit 1
    fi

    echo_info "All prerequisites found!"
}

# Create Kind cluster
create_cluster() {
    echo_info "Creating Kind cluster: $CLUSTER_NAME"

    if kind get clusters 2>/dev/null | grep -q "^${CLUSTER_NAME}$"; then
        echo_warn "Cluster '$CLUSTER_NAME' already exists. Skipping creation."
        return
    fi

    cat <<EOF | kind create cluster --name "$CLUSTER_NAME" --config=-
kind: Cluster
apiVersion: kind.x-k8s.io/v1alpha4
nodes:
  - role: control-plane
    kubeadmConfigPatches:
      - |
        kind: InitConfiguration
        nodeRegistration:
          kubeletExtraArgs:
            node-labels: "ingress-ready=true"
    extraPortMappings:
      - containerPort: 80
        hostPort: 80
        protocol: TCP
      - containerPort: 443
        hostPort: 443
        protocol: TCP
      - containerPort: 30000
        hostPort: 30000
        protocol: TCP
EOF

    echo_info "Cluster created successfully!"
}

# Install kube-prometheus-stack (Prometheus + Grafana)
install_monitoring() {
    echo_info "Installing Prometheus and Grafana..."

    # Add helm repo
    helm repo add prometheus-community https://prometheus-community.github.io/helm-charts
    helm repo update

    # Create monitoring namespace
    kubectl create namespace monitoring --dry-run=client -o yaml | kubectl apply -f -

    # Install kube-prometheus-stack
    helm upgrade --install prometheus prometheus-community/kube-prometheus-stack \
        --namespace monitoring \
        --set grafana.adminPassword=admin \
        --set grafana.service.type=NodePort \
        --set grafana.service.nodePort=30000 \
        --set prometheus.prometheusSpec.serviceMonitorSelectorNilUsesHelmValues=false \
        --wait --timeout 5m

    echo_info "Prometheus and Grafana installed!"
    echo_info "Grafana URL: http://localhost:30000 (admin/admin)"
}

# Install Kyverno
install_kyverno() {
    echo_info "Installing Kyverno..."

    # Add helm repo
    helm repo add kyverno https://kyverno.github.io/kyverno/
    helm repo update

    # Create kyverno namespace
    kubectl create namespace kyverno --dry-run=client -o yaml | kubectl apply -f -

    # Install Kyverno
    helm upgrade --install kyverno kyverno/kyverno \
        --namespace kyverno \
        --set replicaCount=1 \
        --wait --timeout 5m

    echo_info "Kyverno installed!"
}

# Apply Kyverno policies
apply_policies() {
    echo_info "Applying Kyverno policies..."

    kubectl apply -f policies/

    echo_info "Policies applied!"
}

# Build and deploy the API
deploy_api() {
    echo_info "Building and deploying Quota Enforcer API..."

    # Build the Docker image
    docker build -t quota-enforcer:latest .

    # Load the image into Kind
    kind load docker-image quota-enforcer:latest --name "$CLUSTER_NAME"

    # Deploy to cluster
    kubectl apply -f deploy/deployment.yaml

    # Wait for deployment
    kubectl rollout status deployment/quota-enforcer -n quota-enforcer --timeout=120s

    echo_info "API deployed!"
}

# Import Grafana dashboard
import_dashboard() {
    echo_info "Importing Grafana dashboard..."

    # Wait for Grafana to be ready
    kubectl wait --for=condition=ready pod -l app.kubernetes.io/name=grafana -n monitoring --timeout=120s

    # Create ConfigMap with dashboard
    kubectl create configmap quota-enforcer-dashboard \
        --from-file=monitoring/dashboard.json \
        -n monitoring \
        --dry-run=client -o yaml | kubectl apply -f -

    # Label it for Grafana sidecar
    kubectl label configmap quota-enforcer-dashboard \
        grafana_dashboard=1 \
        -n monitoring --overwrite

    echo_info "Dashboard imported!"
}

# Apply Prometheus alerts
apply_alerts() {
    echo_info "Applying Prometheus alerts..."

    kubectl apply -f monitoring/alerts.yaml

    echo_info "Alerts configured!"
}

# Port-forward the API
setup_port_forward() {
    echo_info "Setting up port forwarding for API..."

    # Kill any existing port-forward
    pkill -f "kubectl port-forward.*quota-enforcer" 2>/dev/null || true

    # Start port-forward in background
    kubectl port-forward svc/quota-enforcer -n quota-enforcer 8000:80 &

    sleep 2
    echo_info "API available at http://localhost:8000"
}

# Print summary
print_summary() {
    echo ""
    echo "=============================================="
    echo -e "${GREEN}Setup Complete!${NC}"
    echo "=============================================="
    echo ""
    echo "Access Points:"
    echo "  - API:     http://localhost:8000"
    echo "  - Swagger: http://localhost:8000/docs"
    echo "  - Grafana: http://localhost:30000 (admin/admin)"
    echo ""
    echo "Quick Start:"
    echo "  # Create a namespace"
    echo "  python cli.py create --name team-dev --team platform --template dev"
    echo ""
    echo "  # List namespaces"
    echo "  python cli.py list"
    echo ""
    echo "  # Check status"
    echo "  python cli.py status team-dev"
    echo ""
    echo "Run ./demo.sh to see a full demonstration"
    echo ""
}

# Main
main() {
    echo "=============================================="
    echo "K8s Quota Enforcer - Setup Script"
    echo "=============================================="
    echo ""

    check_prerequisites
    create_cluster

    # Set kubectl context
    kubectl cluster-info --context kind-$CLUSTER_NAME

    install_monitoring
    install_kyverno
    apply_policies
    deploy_api
    import_dashboard
    apply_alerts
    setup_port_forward
    print_summary
}

# Run with optional step selection
if [ "$1" == "--help" ] || [ "$1" == "-h" ]; then
    echo "Usage: $0 [step]"
    echo ""
    echo "Steps:"
    echo "  cluster    - Create Kind cluster only"
    echo "  monitoring - Install Prometheus/Grafana only"
    echo "  kyverno    - Install Kyverno only"
    echo "  api        - Deploy API only"
    echo "  all        - Run full setup (default)"
    exit 0
fi

case "${1:-all}" in
    cluster)
        check_prerequisites
        create_cluster
        ;;
    monitoring)
        install_monitoring
        import_dashboard
        apply_alerts
        ;;
    kyverno)
        install_kyverno
        apply_policies
        ;;
    api)
        deploy_api
        setup_port_forward
        ;;
    all)
        main
        ;;
    *)
        echo_error "Unknown step: $1"
        exit 1
        ;;
esac
