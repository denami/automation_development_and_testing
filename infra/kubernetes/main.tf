terraform {
  required_version = ">= 1.10"
  required_providers {
    yandex = { source = "yandex-cloud/yandex", version = "0.140.1" }
  }
}
variable "log_id" {}
variable "zone" {}
variable "net" {}
variable "subnet" {}
variable "sg" {}
variable "master" {}
variable "node" {}
variable "gpu" {}
variable "k8s" {}
resource "yandex_kubernetes_cluster" "c" {
  name                    = "credit"
  network_id              = var.net
  service_account_id      = var.master
  node_service_account_id = var.node
  cluster_ipv4_range      = "10.96.0.0/16"
  service_ipv4_range      = "10.112.0.0/16"
  network_policy_provider = "CALICO"
  master {
    master_logging {
      enabled                    = true
      events_enabled             = true
      cluster_autoscaler_enabled = true
      log_group_id               = var.log_id
    }
    version            = var.k8s
    public_ip          = true
    security_group_ids = [var.sg]
    zonal {
      zone      = var.zone
      subnet_id = var.subnet
    }
  }
}
resource "yandex_kubernetes_node_group" "pool" {
  for_each    = toset(var.gpu ? ["cpu", "gpu"] : ["cpu"])
  cluster_id  = yandex_kubernetes_cluster.c.id
  name        = "credit-${each.key}"
  version     = var.k8s
  node_labels = { pool = each.key }
  node_taints = each.key == "gpu" ? ["nvidia.com/gpu=present:NoSchedule"] : []
  instance_template {
    platform_id = each.key == "gpu" ? "gpu-standard-v2" : "standard-v3"
    network_interface {
      nat                = false
      subnet_ids         = [var.subnet]
      security_group_ids = [var.sg]
    }
    resources {
      cores  = each.key == "gpu" ? 8 : 4
      memory = each.key == "gpu" ? 48 : 16
      gpus   = each.key == "gpu" ? 1 : 0
    }
    boot_disk {
      type = "network-ssd"
      size = 96
    }
    container_runtime { type = "containerd" }
  }
  allocation_policy {
    location { zone = var.zone }
  }
  scale_policy {
    auto_scale {
      min     = each.key == "gpu" ? 0 : 2
      max     = each.key == "gpu" ? 1 : 5
      initial = each.key == "gpu" ? 0 : 2
    }
  }
}
output "id" { value = yandex_kubernetes_cluster.c.id }
