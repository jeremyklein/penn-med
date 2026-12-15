variable "name" {
  description = "Prefix for every resource name."
  type        = string
}

variable "instance_type" {
  type    = string
  default = "t3.medium"
}

variable "ssh_public_key" {
  description = "Public key allowed to sign in as ubuntu (used by scripts/deploy-host.sh)."
  type        = string
}

variable "ssh_cidr" {
  description = "The one address range allowed to reach port 22."
  type        = string
}

variable "zone_name" {
  description = "Route 53 hosted zone the two host names are created in, e.g. example.com."
  type        = string
}

variable "app_host" {
  description = "Host name of the demo pages (behind a password)."
  type        = string
}

variable "tools_host" {
  description = "Host name of the tools server the Anypoint gateway calls."
  type        = string
}

variable "parameter_prefix" {
  description = "Parameter Store path the instance may read its configuration from, e.g. /pennmed-demo/dev."
  type        = string
}
