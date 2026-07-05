# DGX Spark deployment ও public access guide

এই runbook ধরে নেয় যে পুরো stack—dashboard, gateway, database, Redis এবং vLLM—একটি DGX Spark-এ চলবে। বাইরে থেকে শুধু Nginx-এর HTTPS port `443` (এবং Certbot certificate issuance-এর জন্য `80`) দেখা যাবে। vLLM নিজে public হবে না।

## ১. আগে public IP বিষয়টি পরিষ্কার করুন

DGX-এ ইচ্ছামতো একটি public IP লিখে দিলেই internet সেটি route করবে না। public IPv4 আপনার ISP/hosting provider-কে allocate করতে হয়। DGX সাধারণত router-এর পেছনে private address (`192.168.x.x`, `10.x.x.x`, বা `172.16-31.x.x`) পাবে।

বর্তমান external IPv4 দেখুন:

```bash
curl -4 https://icanhazip.com
```

router-এর WAN address তার admin page-এ দেখুন। দুইটি address একই হলে সাধারণত inbound port-forward করা যাবে। আলাদা হলে, অথবা WAN address `100.64.0.0/10`, `10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`-এর মধ্যে হলে আপনি CGNAT-এর পেছনে আছেন। তখন ISP থেকে static/public IPv4 নিন, অথবা নিচের “CGNAT বিকল্প” ব্যবহার করুন।

সেরা production shape:

```text
Domain → ISP public IPv4 → router ports 80/443 → DGX reserved LAN IP → Nginx
```

একই DGX-এ app ও GPU চললেও Docker private network vLLM/database-কে public exposure থেকে আলাদা রাখে।

## ২. DGX prerequisite যাচাই

DGX terminal-এ:

```bash
uname -m
nvidia-smi
nvcc --version
docker --version
docker compose version
docker run --rm --gpus all nvcr.io/nvidia/cuda:13.0.1-base-ubuntu24.04 nvidia-smi
```

Expected: `uname -m` হবে `aarch64`; Docker ও GPU validation সফল হবে। DGX Spark-এ NVIDIA Container Toolkit সাধারণত preinstalled। Docker permission error হলে:

```bash
sudo usermod -aG docker "$USER"
newgrp docker
docker ps
```

প্রথমে DGX OS update করুন এবং reboot-এর পর আবার `nvidia-smi` যাচাই করুন:

```bash
sudo apt update
sudo apt upgrade
sudo reboot
```

## ৩. project DGX-এ নিন

লোকাল PC থেকে (project-এর parent directory-তে):

```bash
rsync -av --exclude node_modules --exclude .next --exclude .venv --exclude .env \
  Inference/ your-dgx-user@DGX_LAN_IP:~/spark-api/
```

`rsync` না থাকলে zip/USB/SCP ব্যবহার করা যায়। `.env` copy করবেন না; DGX-এ fresh production secrets বানাবেন।

DGX-এ:

```bash
cd ~/spark-api
chmod +x scripts/*.sh
```

## ৪. domain ও DNS

একটি domain/subdomain নিন, যেমন `ai.example.com`। DNS provider-এ:

```text
Type: A
Name: ai
Value: আপনার ISP public IPv4
TTL: 300 (setup-এর সময়)
```

IPv6 নিশ্চিতভাবে configure না করা থাকলে `AAAA` record দেবেন না। ভুল AAAA record থাকলে certificate/API access intermittent fail করতে পারে। DNS propagate হয়েছে কি না অন্য PC থেকে দেখুন:

```bash
dig +short ai.example.com A
```

Dynamic public IP হলে router-supported DDNS ব্যবহার করুন এবং domain-কে DDNS hostname-এ CNAME দিন। serious public service-এর জন্য ISP static IPv4 বেশি নির্ভরযোগ্য।

## ৫. DGX-এর LAN IP reserve করুন

DGX interface/IP দেখুন:

```bash
ip route get 1.1.1.1
hostname -I
```

Router admin page-এর DHCP reservation-এ DGX-এর MAC address-এর জন্য একটি fixed LAN IP রাখুন—ধরা যাক `192.168.1.50`। এটি manual netplan edit-এর চেয়ে নিরাপদ; gateway/DNS ভুল করে DGX offline করার ঝুঁকি কম। reservation-এর পর DHCP renew/reboot করে IP যাচাই করুন।

DGX যদি সরাসরি provider-এর static public subnet-এ থাকে (router নেই), provider আপনাকে IP, prefix, gateway এবং DNS—চারটিই দেবে। সেগুলো ছাড়া network config অনুমান করবেন না। সেই rare topology-তে provider-এর নির্দেশনা অনুযায়ী NetworkManager/netplan configure করুন এবং আগে local console access প্রস্তুত রাখুন।

## ৬. router port forwarding

Router-এ দুইটি TCP rule দিন:

```text
WAN TCP 80  → 192.168.1.50 TCP 80
WAN TCP 443 → 192.168.1.50 TCP 443
```

কখনোই 5432, 6379, 8000, 8001, 9090 বা 3001 forward করবেন না। Router-এর remote administration WAN থেকে বন্ধ রাখুন এবং UPnP off রাখুন।

## ৭. host firewall

প্রথমে SSH access হারাবেন না—সম্ভব হলে Tailscale বা নিজের fixed management IP ব্যবহার করুন। UFW policy:

```bash
sudo ufw default deny incoming
sudo ufw default allow outgoing
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw allow from YOUR_ADMIN_PUBLIC_IP to any port 22 proto tcp
sudo ufw enable
sudo ufw status numbered
```

আপনার admin IP dynamic হলে internet-এ SSH `22` খুলে না রেখে Tailscale install করে Tailscale IP দিয়ে SSH করুন। Docker published ports অনেক Linux firewall setup-এ UFW chain bypass করতে পারে; এই project ইচ্ছাকৃতভাবে কেবল Nginx-এর 80/443 all-interface-এ publish করে, আর Grafana/Prometheus localhost-এ bind করে। Compose edit করে internal service port publish করবেন না।

## ৮. production `.env` বানান

```bash
cd ~/spark-api
./scripts/init-env.sh dgx ai.example.com
```

Script শক্তিশালী random database/JWT/API-key-pepper/admin/Grafana secret লিখে `.env`-কে mode `600` করে। terminal-এ দেখানো initial admin password password manager-এ রাখুন। এরপর `.env` edit করুন:

```bash
nano .env
```

কমপক্ষে এগুলো যাচাই/বদলান:

```dotenv
ADMIN_EMAIL=your-real-email@example.com
HF_TOKEN=hf_your_read_token
HF_MODEL_HANDLE=nvidia/Qwen3-8B-NVFP4
VLLM_SERVED_MODEL_NAME=bangla-chat
DEFAULT_UPSTREAM_MODEL=bangla-chat
VLLM_MAX_MODEL_LEN=8192
VLLM_GPU_MEMORY_UTILIZATION=0.80
```

`HF_TOKEN` Hugging Face read token। gated model হলে model page-এ license accept করতে হবে। API consumer `bangla-chat` alias দেখবে; upstream Hugging Face handle গোপন থাকবে।

বর্তমান NVIDIA DGX Spark vLLM playbook-এর tested NGC tag `.env.example`-এ pin করা আছে। deploy-এর দিনে NVIDIA NGC catalog/playbook-এ newer supported tag থাকলে `VLLM_IMAGE` update করুন। blind `latest` ব্যবহার না করাই reproducible।

## ৯. প্রথম boot

NGC image pull-এ authentication লাগলে:

```bash
docker login nvcr.io
# Username: $oauthtoken
# Password: আপনার NGC API key
```

তারপর:

```bash
docker compose --profile dgx pull
docker compose --profile dgx up -d --build
docker compose ps
docker compose logs -f vllm
```

প্রথমবার image/model download এবং model load-এ সময় লাগবে। log-এ server port 8000 ready দেখলে অন্য terminal-এ:

```bash
docker compose exec api python -c "import urllib.request; print(urllib.request.urlopen('http://vllm:8000/health').read().decode())"
curl -I https://ai.example.com
curl https://ai.example.com/health/ready
```

প্রথম boot-এ Nginx HTTP bootstrap config ব্যবহার করে, যাতে Certbot ACME challenge serve করতে পারে। DNS সঠিক এবং public TCP 80/443 reachable হওয়ার পরে একবার চালান:

```bash
nano .env  # CERTBOT_EMAIL আপনার real email কি না দেখুন
./scripts/enable-https.sh
docker compose logs --tail=200 nginx
curl -I http://ai.example.com
curl -I https://ai.example.com
```

Script Certbot webroot দিয়ে Let’s Encrypt certificate নেয়, `.env`-এর `NGINX_TEMPLATE`-কে TLS config-এ বদলায়, Nginx recreate করে এবং `nginx -t` চালায়। HTTP response এরপর HTTPS-এ redirect হবে। Let’s Encrypt production rate limit এড়াতে rehearsal-এর সময় `.env`-এ `CERTBOT_STAGING=1` দিন; staging certificate browser-trusted নয়। real go-live-এর সময় `CERTBOT_STAGING=0` এবং `CERTBOT_FORCE_RENEWAL=1` করে script একবার চালান, সফল হলে force option আবার `0` করুন।

## ১০. প্রথম login ও end-to-end test

Browser-এ `https://ai.example.com` খুলুন। generated admin password দিয়ে login করুন। `Account` page-এ password বদলান। `API keys` থেকে key create করুন—পুরো key শুধু একবার দেখাবে। তারপর:

```bash
./scripts/smoke-test.sh https://ai.example.com 'sk_live_your_key'
```

OpenAI Python SDK:

```python
from openai import OpenAI

client = OpenAI(
    base_url="https://ai.example.com/v1",
    api_key="sk_live_your_key",
)

with client.chat.completions.stream(
    model="bangla-chat",
    messages=[{"role": "user", "content": "ঢাকা সম্পর্কে দুই লাইন লেখো"}],
) as stream:
    for text in stream.text_stream:
        print(text, end="", flush=True)
```

এই code পৃথিবীর যেকোনো internet-connected PC থেকে চলবে, যদি DNS/public IP/forwarding ঠিক থাকে।

## ১১. monitoring

```bash
docker compose --profile dgx --profile monitoring up -d
ssh -L 3001:127.0.0.1:3001 your-dgx-user@DGX_LAN_OR_TAILSCALE_IP
```

লোকাল browser-এ `http://localhost:3001`। Prometheus datasource auto-provisioned। API metrics যেমন request count, latency, input/output tokens পাওয়া যাবে; vLLM-এর `/metrics`-ও scrape হয়। Grafana public port-forward করবেন না।

GPU-এর live quick checks:

```bash
watch -n 2 nvidia-smi
docker stats
docker compose logs -f --tail=100 vllm api
```

## ১২. reboot, update ও backup

সব service-এ `restart: unless-stopped`, তাই DGX reboot-এর পর Docker daemon উঠলে stack আবার উঠবে। verify:

```bash
sudo systemctl enable --now docker
sudo reboot
# reconnect
cd ~/spark-api && docker compose ps
```

Database backup:

```bash
cd ~/spark-api
./scripts/backup.sh
```

`backups/*.sql.gz` নিয়মিত DGX-এর বাইরে encrypted storage-এ copy করুন। একই disk-এর backup disk failure থেকে রক্ষা করে না। Update flow:

```bash
./scripts/backup.sh
docker compose --profile dgx pull
docker compose --profile dgx up -d --build
./scripts/smoke-test.sh https://ai.example.com 'sk_live_your_key'
```

Model/image change করার আগে NVIDIA support matrix দেখুন; DGX Spark ARM64/GB10 হওয়ায় x86-only image চলবে না।

Certificate renewal প্রতিদিন check করাতে root/user crontab-এ দিন (Certbot শুধু expiry কাছাকাছি হলে renew করবে):

```bash
crontab -e
```

```cron
17 3 * * * cd /home/YOUR_USER/spark-api && ./scripts/renew-certs.sh >> /home/YOUR_USER/spark-api/cert-renew.log 2>&1
```

## ১৩. CGNAT হলে

ISP public/static IPv4 না দিলে router port-forward কাজ করবে না। তিনটি পথ:

1. শুধু আপনার নিজের device-গুলো ব্যবহার করবে: DGX ও client-এ Tailscale; public internet-এ কিছুই expose নয়। সবচেয়ে নিরাপদ।
2. সত্যিকারের public API: একটি ছোট public VPS-এ Nginx/gateway রেখে WireGuard/Tailscale private link দিয়ে DGX vLLM-এ route করুন। architecture spec-এর সবচেয়ে শক্ত production design।
3. Managed tunnel: Cloudflare Tunnel-এর মতো service দিয়ে HTTPS publish করুন। provider limits/terms এবং long-lived SSE streaming support যাচাই করে ব্যবহার করুন।

Public customer-facing service-এর জন্য ২ নম্বর পথ বেশি controllable: home/office IP বদলালেও public endpoint থাকে, DGX address গোপন থাকে, এবং DDoS traffic DGX-এ সরাসরি এসে পড়ে না।

## ১৪. Troubleshooting checklist

### Domain খুলছে না

```bash
dig +short ai.example.com A
curl -4 https://icanhazip.com
sudo ss -lntup | grep -E ':80|:443'
sudo ufw status
docker compose logs nginx
```

Mobile data দিয়ে test করুন; কিছু router NAT loopback support করে না, তাই একই LAN থেকে public domain fail করলেও বাইরে থেকে কাজ করতে পারে।

### `502 Inference server unavailable`

```bash
docker compose ps
docker compose logs --tail=300 vllm
docker compose exec api python -c "import urllib.request; print(urllib.request.urlopen('http://vllm:8000/health').status)"
```

Model এখনও load হচ্ছে, HF access denied, unsupported checkpoint, অথবা memory pressure—vLLM log-এ আসল কারণ থাকবে। ছোট/quantized supported model দিয়ে আবার test করুন।

### Model alias পাওয়া যাচ্ছে না

Fresh database-এ `.env` থেকে model seed হয়। database আগে তৈরি হয়ে গেলে `.env` edit existing row বদলায় না। Admin dashboard-এর Model routes দেখুন; প্রয়োজনে admin API দিয়ে route update করুন বা disposable test deployment-এর volume recreate করুন। production volume কখনো backup ছাড়া delete করবেন না।

### Rate limit বা quota error

Dashboard Usage page-এ daily quota দেখুন। default free plan 60 requests/minute এবং 10,000 tokens/day। Redis quota UTC midnight boundary অনুযায়ী daily key ব্যবহার করে। Admin/database-এ plan limits পরিবর্তন করা যায়।

## ১৫. Go-live security checklist

- [ ] `.env` mode `600`; Git/zip/public share-এ নেই
- [ ] generated admin password বদলানো হয়েছে
- [ ] router admin WAN access ও UPnP বন্ধ
- [ ] শুধু TCP 80/443 forwarded
- [ ] SSH Tailscale/fixed allowlist দিয়ে সীমিত
- [ ] PostgreSQL/Redis/vLLM/Prometheus/Grafana public নয়
- [ ] HTTPS valid; HTTP redirect হচ্ছে
- [ ] API key revoke ও rate limit test করা হয়েছে
- [ ] off-device encrypted backup এবং restore rehearsal আছে
- [ ] DGX power/thermal/network স্থিতিশীল; সম্ভব হলে UPS আছে
- [ ] public users দেওয়ার আগে abuse policy, privacy notice ও alerting ঠিক করা হয়েছে

## Official references

- NVIDIA DGX Spark User Guide: https://docs.nvidia.com/dgx/dgx-spark/
- NVIDIA Container Runtime for Docker: https://docs.nvidia.com/dgx/dgx-spark/nvidia-container-runtime-for-docker.html
- NVIDIA vLLM on DGX Spark playbook: https://build.nvidia.com/spark/vllm/instructions
- vLLM Docker deployment: https://docs.vllm.ai/en/stable/deployment/docker/
