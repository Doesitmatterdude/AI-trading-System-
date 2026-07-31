# Deploying Hermes on AWS or a VPS, and running the eight blocked phases

Eight of the fourteen production-validation phases cannot run in the development
sandbox. They are not blocked on the user's laptop specifically — they are blocked
on **any host with Docker, a real PostgreSQL, a real Redis and reachable Binance**.
An AWS EC2 instance or any VPS satisfies that.

This document is the shortest path from nothing to a completed
`scripts/reality_check.sh` run. It has **not been executed**: see "Why this was not
run for you" at the end.

---

## 0. The one decision that will break your run if you get it wrong

**Do not use a US AWS region.** Binance geo-blocks US IP ranges and answers
`HTTP 451` to `api.binance.com`. Checklist item 2.11 treats `451` as a blocker for
the live-collection phases, and it is: the collector cannot reach the exchange.

| Region | Binance reachable | Use |
|--------|-------------------|-----|
| `us-east-1`, `us-west-2`, any US region | **No — HTTP 451** | Do not use |
| `eu-central-1` (Frankfurt), `eu-west-1` (Ireland) | Expected yes | **Recommended** |
| `ap-southeast-1` (Singapore), `ap-northeast-1` (Tokyo) | Expected yes | Good |

Verify before spending 24 hours, as the very first thing you do on the box:

```bash
curl -s -o /dev/null -w '%{http_code}\n' --max-time 10 https://api.binance.com/api/v3/ping
# 200 = proceed. 451 = wrong region, rebuild elsewhere. 000 = no egress.
```

If you must stay in a US region, the collector would have to target `binance.us`,
which is a **different exchange with a different market list**. That is a code
change, not a configuration change, and it is out of scope for validation.

---

## 1. Sizing

Driven by the thresholds `scripts/benchmark.py` enforces, not by guesswork:
`peak_rss_mb ≤ 1024` for the app, plus PostgreSQL 16 and Redis 7 alongside it, plus
`disk_write_mb_s ≥ 5` and `disk_read_mb_s ≥ 10` at PostgreSQL's data path.

| Resource | Minimum | Recommended | Reason |
|----------|---------|-------------|--------|
| Instance | `t3.small` (2 vCPU, 2 GB) | **`t3.medium` (2 vCPU, 4 GB)** | The app alone is allowed 1 GB peak RSS; PostgreSQL and Redis need the rest. `t3.small` will run but leaves no headroom for the memory-growth check |
| Disk | 20 GB `gp3` | **30 GB `gp3`** | `gp3` baseline is 3000 IOPS / 125 MB/s, far above the 5/10 MB/s thresholds. Leaves room for 24 h of events plus logs |
| OS | Ubuntu 24.04 LTS | Ubuntu 24.04 LTS | Ships Docker Compose v2 ≥ 2.24, which `docker-compose.yml` requires for `env_file: required: false` (TD-08) |
| Egress | HTTPS 443 outbound | — | Binance, PyPI, Docker Hub |
| Ingress | **none** | none | Nothing needs to reach this box. See §5 |

`t3.micro` (1 GB) is **not** enough: the app's own allowance is 1024 MB.

A non-AWS VPS (Hetzner CX22, DigitalOcean 2 GB, Vultr) works identically from §3
onward — only §2 is AWS-specific. Prefer an EU/Asia location, per §0.

**Cost note.** The 24-hour phase means the box lives at least ~30 hours. A
`t3.medium` in `eu-central-1` is roughly $0.048/h on demand, so about **$1.50–2.00**
plus a few cents of `gp3`. Stop or terminate the instance when the run finishes.

---

## 2. Provision (AWS)

Run these from a machine that **has** AWS credentials. The Hermes development
sandbox does not — see the end of this document.

```bash
export AWS_REGION=eu-central-1          # NOT a US region, see §0
export KEY_NAME=hermes-validation
export AMI=$(aws ssm get-parameters --region "$AWS_REGION" \
  --names /aws/service/canonical/ubuntu/server/24.04/stable/current/amd64/hvm/ebs-gp3/ami-id \
  --query 'Parameters[0].Value' --output text)
echo "AMI: $AMI"

# Key pair
aws ec2 create-key-pair --region "$AWS_REGION" --key-name "$KEY_NAME" \
  --query KeyMaterial --output text > ~/.ssh/$KEY_NAME.pem
chmod 400 ~/.ssh/$KEY_NAME.pem

# Security group: egress only, SSH restricted to your own IP
MYIP=$(curl -s https://checkip.amazonaws.com)
SG=$(aws ec2 create-security-group --region "$AWS_REGION" \
  --group-name hermes-validation --description "Hermes validation, egress only" \
  --query GroupId --output text)
aws ec2 authorize-security-group-ingress --region "$AWS_REGION" \
  --group-id "$SG" --protocol tcp --port 22 --cidr "${MYIP}/32"

# Instance
IID=$(aws ec2 run-instances --region "$AWS_REGION" \
  --image-id "$AMI" --instance-type t3.medium --key-name "$KEY_NAME" \
  --security-group-ids "$SG" \
  --block-device-mappings 'DeviceName=/dev/sda1,Ebs={VolumeSize=30,VolumeType=gp3,DeleteOnTermination=true}' \
  --metadata-options 'HttpTokens=required' \
  --tag-specifications 'ResourceType=instance,Tags=[{Key=Name,Value=hermes-validation}]' \
  --query 'Instances[0].InstanceId' --output text)

aws ec2 wait instance-running --region "$AWS_REGION" --instance-ids "$IID"
IP=$(aws ec2 describe-instances --region "$AWS_REGION" --instance-ids "$IID" \
  --query 'Reservations[0].Instances[0].PublicIpAddress' --output text)
echo "ssh -i ~/.ssh/$KEY_NAME.pem ubuntu@$IP"
```

`HttpTokens=required` forces IMDSv2, which prevents the SSRF-to-credential-theft
path against the instance metadata service.

---

## 3. Prepare the host

```bash
ssh -i ~/.ssh/$KEY_NAME.pem ubuntu@$IP

# FIRST: is Binance reachable from this region? Do not skip (§0).
curl -s -o /dev/null -w 'binance: %{http_code}\n' --max-time 10 \
  https://api.binance.com/api/v3/ping

sudo apt-get update && sudo apt-get install -y \
  docker.io docker-compose-v2 git python3-venv python3-pip postgresql-client redis-tools
sudo usermod -aG docker ubuntu && exit          # re-login for the group to apply
```

Re-connect, then confirm the versions the repository actually requires:

```bash
docker compose version     # MUST be >= 2.24 for env_file: required: false (TD-08)
psql --version             # 16.x client
python3 --version          # 3.12+ required by pyproject.toml
```

If `docker compose version` is below 2.24, install Compose from Docker's own
apt repository — `docker-compose config` will otherwise fail to parse
`docker-compose.yml`.

---

## 4. Clone, install, and run the phases

```bash
git clone https://github.com/Doesitmatterdude/AI-trading-System-.git
cd AI-trading-System-
git checkout milestone1-production-validation

python3 -m venv .venv && source .venv/bin/activate
pip install -e '.[dev]'
```

If `pip install` dies here, the most likely culprit is `pandas-ta>=0.3.14b1`
(TD-13) — a declared dependency that nothing in the codebase imports.

### 4.1 First, prove nothing is stubbed (checklist 1.22)

This is the single most valuable thing this host gives you. Every local result so
far was produced with `sqlalchemy`, `pydantic`, `structlog`, `ccxt`,
`pydantic_settings` and `aiosqlite` substituted by `tests/stubs.py` (TD-18).

```bash
pytest -q 2>&1 | grep -c 'stubbed third-party package'   # MUST print 0
pytest -q                                                # expect 1157 passed, 5 skipped
```

`0` means the suite ran against the real libraries for the first time. The 5 skips
become runnable once PostgreSQL and Redis are up.

### 4.2 Then everything from phase 2 onward, unattended

```bash
export HERMES_DATABASE_URL='postgresql+asyncpg://hermes:hermes@localhost:5432/hermes'
export HERMES_REDIS_URL='redis://localhost:6379/0'
export PGHOST=localhost PGPORT=5432 PGUSER=hermes PGPASSWORD=hermes PGDATABASE=hermes

docker compose up -d postgres redis
docker compose ps                      # both must show Up (healthy)

nohup scripts/reality_check.sh > reality-check.out 2>&1 &
tail -f reality-check.out
```

Use `tmux` or `nohup` — the run exceeds 24 hours and a dropped SSH session must not
kill it.

Exit codes: `2` preconditions, `10` startup, `20` the 24-hour run, `30` database,
`40` recovery, `50` chaos, `60` performance.

### 4.3 Mapping to the eight blocked phases

| Blocked phase | Command on this host | Checklist |
|---------------|----------------------|-----------|
| 3 — Docker build | `docker compose build && docker compose config` | 1.19, 1.21, 2.16, 2.17 |
| 4 — Infrastructure | `scripts/reality_check.sh startup` | 2.1–2.10 |
| 5 — Live Binance | `python3 scripts/smoke_binance.py --exchange binance --timeout 60` | 2.11–2.13 |
| 6 — 24-hour run | `scripts/reality_check.sh run` | 3.1–3.10 |
| 7 — Database validation | `scripts/reality_check.sh db` | 4.1–4.9 |
| 8 — Recovery | `scripts/reality_check.sh recovery` | 5.1–5.10 |
| 9 — Chaos | `scripts/reality_check.sh chaos` | 6.1–6.11 |
| 10 — Performance | `scripts/reality_check.sh performance` | 7.1–7.11 |

Also capture the coverage number that has never been measured (TD-28):

```bash
pytest -q --cov=hermes --cov-report=term-missing | tail -20
```

Then tick `VERIFICATION_CHECKLIST.md` and replace each
`BLOCKED — needs user's machine` label in `REALITY_CHECK_REPORT.md` with what you
measured.

---

## 5. Before you expose this to anything

The deployment artefacts have four known hardening gaps, all **TD-24, all P1, none
fixed**, because none could be tested in the sandbox:

1. **The container runs as root** — `docker/Dockerfile` has no `USER` directive.
2. **No multi-stage build** — `build-essential` and `libpq-dev` ship in the image.
3. **Redis is unauthenticated**, and `docker-compose.yml` publishes `6379`.
4. **PostgreSQL `5432` is published** with the default `hermes:hermes` credentials
   (TD-16).

For a **validation run** on a throwaway instance with an egress-only security group
(§2), these are acceptable: nothing can reach the published ports from outside. The
security group is what protects you, so do not widen it.

For anything **persistent or internet-facing**, apply the fixes in TD-24 first,
then re-run checklist items 2.16, 2.17, 3.10 and 5.5 — those four prove the app
still starts, stops cleanly and can still write its checkpoint file **as a non-root
user**, which is exactly what an untested privilege change breaks.

Do not put this behind a public load balancer. Hermes has no HTTP API, no
authentication and no authorisation; the published `8000` is unused.

---

## 6. Tear down

```bash
aws ec2 terminate-instances --region "$AWS_REGION" --instance-ids "$IID"
aws ec2 wait instance-terminated --region "$AWS_REGION" --instance-ids "$IID"
aws ec2 delete-security-group --region "$AWS_REGION" --group-id "$SG"
aws ec2 delete-key-pair --region "$AWS_REGION" --key-name "$KEY_NAME"
```

Copy `reality-check-*/` off the box **before** terminating — it holds `SUMMARY.txt`,
`run-samples.csv` and `memory-growth.txt`, which are the evidence for phases 6, 7
and 10.

```bash
scp -i ~/.ssh/$KEY_NAME.pem -r ubuntu@$IP:AI-trading-System-/reality-check-* ./
```

---

## Why this was not run for you

**Measured in the development sandbox, not assumed:**

```
$ aws --version
aws-cli/2.33.15 Python/3.9.25 Linux/6.1.176-221.360.amzn2023.x86_64
$ aws sts get-caller-identity
Unable to locate credentials. You can configure credentials by running "aws login".
$ ls ~/.aws
ls: cannot access '/root/.aws': No such file or directory

$ curl -s -o /dev/null -w '%{http_code}\n' --max-time 6 https://ec2.us-east-1.amazonaws.com/
000
$ curl -s -o /dev/null -w '%{http_code}\n' --max-time 6 https://sts.amazonaws.com/
000
$ curl -s -o /dev/null -w '%{http_code}\n' --max-time 6 https://registry-1.docker.io/
000
$ curl -s -o /dev/null -w '%{http_code}\n' --max-time 6 https://github.com/
000

$ timeout 6 bash -c 'cat < /dev/null > /dev/tcp/1.1.1.1/22'
blocked
```

The `aws` CLI is installed, but there is **no AWS account attached to this sandbox**,
every AWS API endpoint is unreachable (HTTP 000), `AWS_EC2_METADATA_DISABLED` is
set, and **outbound SSH is blocked**, so no VPS can be reached either. The network
mode is INTEGRATIONS_ONLY.

So provisioning an instance, building an image and running the eight phases could
not be done from here, and none of it was simulated or reported as done. Running
the commands above on a host with credentials is what closes the gap — and it is
the only remaining work between this branch and a justified release tag.
