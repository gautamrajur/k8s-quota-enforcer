#!/bin/bash
# Demo script for K8s Quota Enforcer
# Demonstrates namespace creation, policy enforcement, and monitoring

set -e

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

API_URL="${QUOTA_ENFORCER_API_URL:-http://localhost:8000}"

echo_step() {
    echo ""
    echo -e "${BLUE}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"
    echo -e "${BLUE}Step: $1${NC}"
    echo -e "${BLUE}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"
}

echo_info() {
    echo -e "${GREEN}→${NC} $1"
}

echo_warn() {
    echo -e "${YELLOW}!${NC} $1"
}

echo_error() {
    echo -e "${RED}✗${NC} $1"
}

pause() {
    echo ""
    read -p "Press Enter to continue..."
}

# Check API health
check_api() {
    echo_step "Checking API Health"

    python cli.py health

    pause
}

# Create a namespace using the CLI
create_namespace() {
    echo_step "Creating Namespace with Quotas"

    echo_info "Creating 'demo-team' namespace with 'dev' template..."
    echo ""

    python cli.py create --name demo-team --team platform --template dev

    echo ""
    echo_info "Namespace created! Let's verify it exists in Kubernetes..."
    echo ""

    kubectl get namespace demo-team -o wide
    echo ""
    kubectl get resourcequota -n demo-team
    echo ""
    kubectl get limitrange -n demo-team

    pause
}

# Show namespace status
show_status() {
    echo_step "Checking Namespace Status"

    python cli.py status demo-team

    pause
}

# Try to deploy a pod without resource limits (should be blocked)
test_policy_enforcement() {
    echo_step "Testing Policy Enforcement"

    echo_info "Attempting to deploy a pod WITHOUT resource limits..."
    echo_warn "This should be BLOCKED by Kyverno policy!"
    echo ""

    cat <<EOF
apiVersion: v1
kind: Pod
metadata:
  name: bad-pod
  namespace: demo-team
spec:
  containers:
  - name: nginx
    image: nginx:alpine
    # Notice: NO resource limits defined!
EOF

    echo ""

    # Try to create the pod (expect failure)
    if kubectl apply -f - <<EOF 2>&1
apiVersion: v1
kind: Pod
metadata:
  name: bad-pod
  namespace: demo-team
spec:
  containers:
  - name: nginx
    image: nginx:alpine
EOF
    then
        echo_error "Pod was created! Policy may not be working."
    else
        echo ""
        echo -e "${GREEN}✓ Pod was BLOCKED by Kyverno policy as expected!${NC}"
    fi

    pause
}

# Deploy a compliant pod
deploy_compliant_pod() {
    echo_step "Deploying Compliant Pod"

    echo_info "Now deploying a pod WITH proper resource limits..."
    echo ""

    cat <<EOF | kubectl apply -f -
apiVersion: v1
kind: Pod
metadata:
  name: good-pod
  namespace: demo-team
  labels:
    app: demo
spec:
  containers:
  - name: nginx
    image: nginx:alpine
    resources:
      requests:
        cpu: "100m"
        memory: "128Mi"
      limits:
        cpu: "200m"
        memory: "256Mi"
EOF

    echo ""
    echo -e "${GREEN}✓ Pod created successfully!${NC}"
    echo ""

    echo_info "Waiting for pod to be ready..."
    kubectl wait --for=condition=ready pod/good-pod -n demo-team --timeout=60s

    echo ""
    kubectl get pod -n demo-team

    pause
}

# Show updated usage
show_updated_usage() {
    echo_step "Showing Updated Resource Usage"

    echo_info "Let's check the namespace status after deploying the pod..."
    echo ""

    python cli.py status demo-team

    echo ""
    echo_info "The quota usage should now show the resources consumed by good-pod"

    pause
}

# Test privileged container policy
test_privileged_policy() {
    echo_step "Testing Privileged Container Policy"

    echo_info "Attempting to deploy a PRIVILEGED container..."
    echo_warn "This should also be BLOCKED!"
    echo ""

    if kubectl apply -f - <<EOF 2>&1
apiVersion: v1
kind: Pod
metadata:
  name: privileged-pod
  namespace: demo-team
spec:
  containers:
  - name: nginx
    image: nginx:alpine
    resources:
      limits:
        cpu: "100m"
        memory: "128Mi"
    securityContext:
      privileged: true
EOF
    then
        echo_error "Privileged pod was created! Policy may not be working."
    else
        echo ""
        echo -e "${GREEN}✓ Privileged container was BLOCKED by policy!${NC}"
    fi

    pause
}

# List all namespaces
list_namespaces() {
    echo_step "Listing All Managed Namespaces"

    python cli.py list

    pause
}

# Show Grafana info
show_grafana() {
    echo_step "Grafana Dashboard"

    echo_info "The Grafana dashboard is available at:"
    echo ""
    echo "  URL:      http://localhost:30000"
    echo "  Username: admin"
    echo "  Password: admin"
    echo ""
    echo_info "Navigate to Dashboards → K8s Quota Enforcer to see:"
    echo "  - CPU quota utilization by namespace"
    echo "  - Memory quota utilization by namespace"
    echo "  - Top resource consumers table"
    echo "  - Active alerts panel"
    echo ""

    pause
}

# Cleanup
cleanup() {
    echo_step "Cleanup"

    read -p "Delete demo namespace and pods? (y/N) " -n 1 -r
    echo ""

    if [[ $REPLY =~ ^[Yy]$ ]]; then
        echo_info "Cleaning up..."
        python cli.py delete demo-team --yes || true
        echo -e "${GREEN}✓ Cleanup complete${NC}"
    else
        echo_info "Skipping cleanup. Run 'python cli.py delete demo-team' to clean up later."
    fi
}

# Print summary
print_summary() {
    echo ""
    echo -e "${GREEN}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"
    echo -e "${GREEN}Demo Complete!${NC}"
    echo -e "${GREEN}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"
    echo ""
    echo "What we demonstrated:"
    echo "  ✓ Created namespace with automatic resource quotas"
    echo "  ✓ Blocked pod deployment without resource limits (Kyverno)"
    echo "  ✓ Blocked privileged container (Kyverno)"
    echo "  ✓ Successfully deployed compliant workload"
    echo "  ✓ Tracked resource usage against quotas"
    echo ""
    echo "Key Components:"
    echo "  - FastAPI service for namespace management"
    echo "  - Kyverno policies for enforcement"
    echo "  - Prometheus + Grafana for monitoring"
    echo "  - CLI tool for easy interaction"
    echo ""
}

# Main
main() {
    echo ""
    echo -e "${GREEN}╔══════════════════════════════════════════════════╗${NC}"
    echo -e "${GREEN}║     K8s Quota Enforcer - Demo Script            ║${NC}"
    echo -e "${GREEN}╚══════════════════════════════════════════════════╝${NC}"
    echo ""

    check_api
    create_namespace
    show_status
    test_policy_enforcement
    deploy_compliant_pod
    show_updated_usage
    test_privileged_policy
    list_namespaces
    show_grafana
    cleanup
    print_summary
}

# Run specific step or all
if [ "$1" == "--help" ] || [ "$1" == "-h" ]; then
    echo "Usage: $0 [step]"
    echo ""
    echo "Steps:"
    echo "  create   - Create demo namespace only"
    echo "  policy   - Test policy enforcement only"
    echo "  deploy   - Deploy compliant pod only"
    echo "  cleanup  - Cleanup demo resources"
    echo "  all      - Run full demo (default)"
    exit 0
fi

case "${1:-all}" in
    create)
        create_namespace
        ;;
    policy)
        test_policy_enforcement
        test_privileged_policy
        ;;
    deploy)
        deploy_compliant_pod
        show_updated_usage
        ;;
    cleanup)
        cleanup
        ;;
    all)
        main
        ;;
    *)
        echo "Unknown step: $1"
        exit 1
        ;;
esac
