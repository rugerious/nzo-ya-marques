# Job radar

Every 3 hours a Lambda searches the Reed Jobseeker API by **skills, not job titles**, runs each new posting through a deterministic sieve and stores it in DynamoDB.

| Verdict | Meaning |
|---|---|
| `exclude` | The posting explicitly asks for something that rules it out (security clearance, nationality, multi-year history checks). |
| `check` | Vague checks mentioned; a human decides. |
| `keep` | No blocking signal. |

Every verdict carries the exact sentence that triggered it.

```
EventBridge Scheduler (3h) → Lambda → Reed API (search + details)
                                   → sieve (rules, no AI)
                                   → DynamoDB (dedupe, last_seen, expiry, TTL)
```

## Layout

```
src/       handler.py (the run), reed.py (API client), sieve.py (rules)
tests/     unittest suite + real posting excerpts
config/    searches.example.json — the real list lives in SSM, never in Git
../infra/job-radar/  Terraform module (called from infra/job-radar.tf)
```

## Run the tests

```bash
python3 -m unittest discover -s tests -v
```

## Deploy

1. Get a free key at reed.co.uk/developers/jobseeker.
2. Store it in SSM without it touching your shell history:

   ```bash
   read -rs REED_KEY && aws ssm put-parameter --name /nzo/job-radar/reed-api-key --type SecureString --value "$REED_KEY" && unset REED_KEY
   ```

3. Store the private search list (copy and edit the example first):

   ```bash
   cp config/searches.example.json config/searches.json   # then edit it
   aws ssm put-parameter --name /nzo/job-radar/searches --type String --value file://config/searches.json
   ```

4. The module is already called from the site's Terraform root (`infra/job-radar.tf`).
5. From `infra/`: `terraform init -upgrade`, `terraform plan`, then `terraform apply`.
6. First run by hand, then check the table:

   ```bash
   aws lambda invoke --function-name nzo-job-radar /dev/stdout
   ```

## Adzuna (second source, optional)

Adzuna aggregates thousands of boards and employer sites, but its API shares only a snippet of each ad. So:

- it runs **once a day** (one page per search, a pause between calls), to stay inside the free key's limits;
- a snippet with no blocking signal becomes **check**, never keep: open the ad before applying;
- jobs that appear on both Reed and Adzuna show up twice, on purpose.

Turn it on by storing the keys (from developer.adzuna.com) in SSM; without them the radar runs on Reed alone:

```bash
read -r -p "Adzuna app_id: " AID && read -rs -p "Adzuna app_key: " AKEY && echo && aws ssm put-parameter --name /nzo/job-radar/adzuna-keys --type SecureString --value "{\"app_id\":\"$AID\",\"app_key\":\"$AKEY\"}" --overwrite && unset AID AKEY
```

## Measuring the sieve

`tools/sieve_check.py` draws a sample of real postings (mostly keep, because a false keep is the costly mistake), and scores your own reading against the sieve:

```bash
aws dynamodb scan --table-name nzo-job-radar-jobs --output json > /tmp/scan.json
python3 job-radar/tools/sieve_check.py sample sieve-sample.csv < /tmp/scan.json
# read each ad, write keep / check / exclude in the "mine" column, then:
python3 job-radar/tools/sieve_check.py score sieve-sample.csv
```
