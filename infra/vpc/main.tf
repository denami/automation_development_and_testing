terraform {
  required_version = ">= 1.10"
  required_providers {
    yandex = { source = "yandex-cloud/yandex", version = "0.140.1" }
  }
}
variable "zone" {}
variable "admin" {}
resource "yandex_vpc_network" "n" { name = "credit" }
resource "yandex_vpc_gateway" "nat" {
  name = "credit-nat"
  shared_egress_gateway {}
}
resource "yandex_vpc_route_table" "rt" {
  network_id = yandex_vpc_network.n.id
  static_route {
    destination_prefix = "0.0.0.0/0"
    gateway_id         = yandex_vpc_gateway.nat.id
  }
}
resource "yandex_vpc_subnet" "s" {
  network_id     = yandex_vpc_network.n.id
  zone           = var.zone
  v4_cidr_blocks = ["10.80.0.0/20"]
  route_table_id = yandex_vpc_route_table.rt.id
}
resource "yandex_vpc_security_group" "sg" {
  network_id = yandex_vpc_network.n.id
  ingress {
    protocol          = "ANY"
    predefined_target = "self_security_group"
  }
  ingress {
    protocol       = "ANY"
    v4_cidr_blocks = ["10.96.0.0/16", "10.112.0.0/16", "10.80.0.0/20"]
  }
  ingress {
    protocol          = "TCP"
    predefined_target = "loadbalancer_healthchecks"
    from_port         = 0
    to_port           = 65535
  }
  dynamic "ingress" {
    for_each = [443, 6443]
    content {
      protocol       = "TCP"
      port           = ingress.value
      v4_cidr_blocks = [var.admin]
    }
  }
  ingress {
    protocol       = "TCP"
    from_port      = 30000
    to_port        = 32767
    v4_cidr_blocks = [var.admin]
  }
  egress {
    protocol       = "ANY"
    v4_cidr_blocks = ["0.0.0.0/0"]
  }
}
output "net" { value = yandex_vpc_network.n.id }
output "subnet" { value = yandex_vpc_subnet.s.id }
output "sg" { value = yandex_vpc_security_group.sg.id }
