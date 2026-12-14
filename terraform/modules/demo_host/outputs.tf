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

output "pages_cdn_url" {
  value = "https://${aws_cloudfront_distribution.pages.domain_name}"
}
