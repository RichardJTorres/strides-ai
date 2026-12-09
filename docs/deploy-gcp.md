# Deploying to a free Google Cloud VM

This runs Strides on Google Cloud's Always Free `e2-micro`. CI publishes a new image on every
merge to `main`, and the VM pulls it within a few minutes. [Tailscale](https://tailscale.com)
(free for personal use) gives the app an HTTPS address that only your own devices can reach, so
no web port is opened and no domain is needed.

You need a Google Cloud account, a free Tailscale account, your Strava API app and an LLM key.

## 1. Make the image public (once)

After the first merge to `main` has published an image, open GitHub → your profile →
**Packages** → `strides-ai` → **Package settings** → **Change visibility** → **Public**. The VM
pulls the image without credentials, so it can't pull a private package. The image contains no
secrets.

## 2. Create the VM

In the [Cloud Console](https://console.cloud.google.com/compute/instancesAdd), or in Cloud Shell:

```bash
gcloud compute instances create strides \
  --zone=us-west1-b --machine-type=e2-micro \
  --image-family=debian-12 --image-project=debian-cloud \
  --boot-disk-size=30GB --boot-disk-type=pd-standard
```

Stay inside the free tier:

- **Region:** `us-west1`, `us-central1` or `us-east1`.
- **Disk:** *Standard persistent disk*, up to 30 GB. The console defaults to a *Balanced* disk,
  and that one is billed.
- **External IP:** keep the default ephemeral IPv4. The VM needs outbound internet to pull images
  and to reach Strava and the LLM. Without a public IP that would take Cloud NAT, which also costs
  money. The IPv4 costs about $3.65 a month.
- **Firewall:** leave *Allow HTTP/HTTPS traffic* unticked. Tailscale makes only outbound
  connections.

The app's data (SQLite database, Strava token, uploads) lives on the boot disk in
`/opt/strides/data`, and it survives restarts and image updates.

## 3. Run the setup script

SSH in (**SSH** button in the console, or `gcloud compute ssh strides --zone=us-west1-b`), then:

```bash
curl -fsSL https://raw.githubusercontent.com/RichardJTorres/strides-ai/main/deploy/setup-vm.sh | bash
```

It adds 1 GB of swap and installs Docker and Tailscale. It also puts `docker-compose.yml`
and the update timer in place, and writes `/opt/strides/.env` with a generated `APP_PASSWORD`.
Then it stops. Do step 4 next, because `.env` needs the address that Tailscale gives you.

## 4. Tailscale

On the VM:

```bash
sudo tailscale up
```

Open the link it prints and sign in. In the [admin console](https://login.tailscale.com/admin/dns),
turn on **MagicDNS** and **HTTPS Certificates**. Then:

```bash
sudo tailscale serve --bg 8000
```

It prints the app's address, for example `https://strides.tail1234.ts.net`. The app isn't
running yet, so the address won't load. Now fill in the settings:

```bash
sudo nano /opt/strides/.env
```

Set `STRAVA_CLIENT_ID`, `STRAVA_CLIENT_SECRET`, `ANTHROPIC_API_KEY` (or another provider's key)
and `PUBLIC_URL` (the address above). Then run the same `curl ... | bash` line from step 3
again. It starts the app and the update timer, and it waits for the health check.

Install the Tailscale app on your phone and laptop and sign in with the same account. The address
works only on devices signed in to your tailnet. Everywhere else it doesn't resolve.

## 5. Strava callback domain

At <https://www.strava.com/settings/api>, set **Authorization Callback Domain** to the host from
step 4 (for example `strides.tail1234.ts.net`, with no `https://`). Strava only redirects your own
browser there, so the address doesn't need to be public. Then open the app, sign in with
`APP_PASSWORD` (it's in `/opt/strides/.env`), and connect Strava from Settings.

## Day to day

- **Deploys:** merge to `main`. CI tests, builds and publishes, and the VM updates within about 6 minutes (3–4 for CI, up to 2 for the timer, plus restart time).
- **Logs:** `cd /opt/strides && sudo docker compose logs -f`
- **Update now:** `sudo systemctl start strides-update.service`
- **Slow first start:** on the e2-micro's shared CPU the app can take a minute or two to answer
  after a restart. The setup script waits up to 5 minutes and then prints the container logs.
- **Changed deploy files:** re-run the setup script. It refreshes the timer and service files
  and keeps your `.env` and compose file.
- **Roll back:** in `/opt/strides/docker-compose.yml`, set `image:` to `...:sha-<commit>`, then
  run `sudo docker compose up -d`. While the tag is pinned, the timer only re-pulls that tag.
  Re-running the setup script keeps your compose file. To get a newer one from the repo, delete
  it first.
- **Back up:** copy `/opt/strides/data`, or take a disk snapshot in the console.
