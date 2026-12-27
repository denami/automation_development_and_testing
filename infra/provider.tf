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
terraform {
  backend "s3" {
    endpoints                   = { s3 = "https://storage.yandexcloud.net" }
    region                      = "ru-central1"
    key                         = "credit/main.tfstate"
    skip_credentials_validation = true
    skip_region_validation      = true
    skip_requesting_account_id  = true
    skip_metadata_api_check     = true
    skip_s3_checksum            = true
    use_path_style              = true
  }
}
variable "cloud" {}
variable "folder" {}
variable "zone" { default = "ru-central1-a" }
variable "admin_cidr" {
  type = string
  validation {
    condition     = can(cidrhost(var.admin_cidr, 0)) && try(tonumber(split("/", var.admin_cidr)[1]) >= 24, false)
    error_message = "Use a trusted IPv4 /24 to /32."
  }
}
variable "bucket" {}
variable "master_sa" {}
variable "node_sa" {}
variable "gpu" { default = false }
variable "k8s_version" { type = string }
module "vpc" {
  source = "./vpc"
  zone   = var.zone
  admin  = var.admin_cidr
}
module "kubernetes" {
  log_id = module.monitoring.log_id
  source = "./kubernetes"
  zone   = var.zone
  net    = module.vpc.net
  subnet = module.vpc.subnet
  sg     = module.vpc.sg
  master = var.master_sa
  node   = var.node_sa
  gpu    = var.gpu
  k8s    = var.k8s_version
}
module "storage" {
  source = "./storage"
  bucket = var.bucket
}
module "monitoring" {
  source = "./monitoring"
  folder = var.folder
}
output "cluster_id" { value = module.kubernetes.id }
