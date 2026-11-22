resource "aws_db_subnet_group" "main" {
  name        = "${local.name_prefix}-db-subnets"
  description = "Private subnets for TicketDesk PostgreSQL"
  subnet_ids  = aws_subnet.private[*].id

  tags = { Name = "${local.name_prefix}-db-subnets" }
}

resource "aws_db_parameter_group" "main" {
  name        = "${local.name_prefix}-pg16"
  family      = "postgres${var.db_engine_version}"
  description = "TicketDesk PostgreSQL parameters"

  parameter {
    name  = "log_min_duration_statement"
    value = "1000"
  }

  parameter {
    name  = "rds.force_ssl"
    value = "1"
  }

  tags = { Name = "${local.name_prefix}-pg16" }
}

resource "aws_db_instance" "main" {
  identifier = "${local.name_prefix}-db"

  engine         = "postgres"
  engine_version = var.db_engine_version
  instance_class = var.db_instance_class

  db_name  = var.db_name
  username = var.db_username
  password = random_password.db.result

  allocated_storage     = var.db_allocated_storage
  max_allocated_storage = var.db_allocated_storage * 5
  storage_type          = "gp3"
  storage_encrypted     = true

  db_subnet_group_name   = aws_db_subnet_group.main.name
  vpc_security_group_ids = [aws_security_group.db.id]
  parameter_group_name   = aws_db_parameter_group.main.name

  # Never reachable from the internet: private subnets + SG-referenced ingress.
  publicly_accessible = false
  multi_az            = false

  backup_retention_period    = var.db_backup_retention_days
  backup_window              = "18:30-19:00"
  maintenance_window         = "sun:19:30-sun:20:30"
  copy_tags_to_snapshot      = true
  auto_minor_version_upgrade = true

  deletion_protection       = var.deletion_protection
  skip_final_snapshot       = false
  final_snapshot_identifier = "${local.name_prefix}-db-final"

  performance_insights_enabled    = false
  enabled_cloudwatch_logs_exports = ["postgresql"]

  apply_immediately = false

  tags = { Name = "${local.name_prefix}-db" }

  lifecycle {
    ignore_changes = [password]
  }
}
