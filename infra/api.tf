# Private API behind CloudFront at /api/* (task 3.3). Only Cognito ID tokens
# issued for the site's app client get past the authorizer.
module "api" {
  source     = "./api"
  source_dir = "${path.root}/../api/src"
  issuer     = module.auth.issuer
  audience   = module.auth.client_id
}
