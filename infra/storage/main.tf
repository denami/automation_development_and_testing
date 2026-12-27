terraform {
  required_version = ">= 1.10"
  required_providers {
    yandex = { source = "yandex-cloud/yandex", version = "0.140.1" }
  }
}
variable "bucket" {}
resource "yandex_storage_bucket" "data" {
  bucket = var.bucket
  versioning { enabled = true }
  lifecycle { prevent_destroy = true }
}
