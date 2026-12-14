variable "ssh_public_key" {
  type = string
}

variable "ssh_cidr" {
  type = string
}

variable "zone_name" {
  type = string
}

variable "app_label" {
  description = "First label of the demo's host name; the tools server gets <label>-tools."
  type        = string
  default     = "agentdemo"
}
