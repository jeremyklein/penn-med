output "public_ip" {
  value = module.demo_host.public_ip
}

output "instance_id" {
  value = module.demo_host.instance_id
}

output "app_url" {
  value = module.demo_host.app_url
}

output "tools_url" {
  value = module.demo_host.tools_url
}

output "pages_cdn_url" {
  value = module.demo_host.pages_cdn_url
}
