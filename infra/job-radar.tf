# Job radar: a private pipeline next to the site. Nothing here is public on the web;
# the jobs it collects live only in DynamoDB. Code in ../job-radar/src.
module "job_radar" {
  source     = "./job-radar"
  source_dir = "${path.root}/../job-radar/src"
}

output "job_radar_function" {
  value = module.job_radar.function_name
}
