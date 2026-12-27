terraform {
  required_version = ">= 1.10"
  required_providers {
    yandex = { source = "yandex-cloud/yandex", version = "0.140.1" }
  }
}
provider "yandex" {
  folder_id = var.folder
  cloud_id  = var.cloud
  zone      = var.zone
}
variable "zone" { default = "ru-central1-a" }
variable "cloud" {}
variable "folder" {}
variable "bucket" {}
resource "yandex_storage_bucket" "state" {
  bucket = var.bucket
  versioning { enabled = true }
  lifecycle { prevent_destroy = true }
}
