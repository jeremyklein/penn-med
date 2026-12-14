output "public_ip" {
  value = aws_eip.host.public_ip
}

output "instance_id" {
  value = aws_instance.host.id
}

output "app_url" {
  value = "https://${var.app_host}"
}

output "tools_url" {
  value = "https://${var.tools_host}"
}
