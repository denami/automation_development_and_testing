terraform {
  required_version = ">= 1.10"
  required_providers {
    yandex = { source = "yandex-cloud/yandex", version = "0.140.1" }
  }
}
variable "folder" {}
resource "yandex_logging_group" "credit" {
  name             = "credit"
  folder_id        = var.folder
  retention_period = "168h"
}
resource "yandex_monitoring_dashboard" "nodes" {
  name = "credit-cpu"
  widgets {
    chart {
      title = "Compute CPU"
      queries {
        target {
          query = "cpu_usage{service=\"compute\", folderId=\"${var.folder}\", resource_id=\"*\"}"
        }
      }
    }
  }
}
output "log_id" { value = yandex_logging_group.credit.id }
