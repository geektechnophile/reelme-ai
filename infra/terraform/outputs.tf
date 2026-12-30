output "vpc_id" { value = module.network.vpc_id }
output "database_endpoint" {
  value     = module.database.endpoint
  sensitive = true
}
output "media_bucket" { value = module.media_bucket.bucket }
output "ecs_cluster_arn" { value = aws_ecs_cluster.core.arn }
output "task_role_arn" { value = aws_iam_role.task.arn }
output "log_groups" { value = [for group in aws_cloudwatch_log_group.service : group.name] }
