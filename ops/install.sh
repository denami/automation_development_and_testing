#!/usr/bin/env bash
set -euo pipefail
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts
helm repo add grafana https://grafana.github.io/helm-charts
helm repo update
install_chart(){
 helm upgrade --install "$@" -n monitoring --create-namespace --wait --timeout 15m
}
install_chart obs prometheus-community/kube-prometheus-stack --version 96.11.0 -f ops/obs.yaml
kubectl apply -n monitoring -f ops/rules.yaml -f ops/dashboard.yaml
install_chart push prometheus-community/prometheus-pushgateway --version 3.11.2 --set fullnameOverride=push --set serviceMonitor.enabled=true --set serviceMonitor.honorLabels=true --set serviceMonitor.additionalLabels.release=obs
install_chart loki grafana/loki --version 6.29.0 -f ops/loki.yaml
install_chart alloy grafana/alloy --version 1.17.0 -f ops/alloy.yaml
