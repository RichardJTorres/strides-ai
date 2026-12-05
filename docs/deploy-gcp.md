# Deploying to a free Google Cloud VM

This runs Strides on Google Cloud's Always Free `e2-micro`. CI publishes a new image on every
merge to `main`, and the VM pulls it within about 5 minutes. Cloudflare Tunnel exposes the app
over HTTPS without opening any web port on the VM, and Cloudflare Access adds a login in front.

You need a Google Cloud account, a Cloudflare account with a domain on it, your Strava API app,
and an LLM key.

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
- **Firewall:** leave *Allow HTTP/HTTPS traffic* unticked. The tunnel makes only outbound
  connections.

The app's data (SQLite database, Strava token, uploads) lives on the boot disk in
`/opt/strides/data`, and it survives restarts and image updates.

## 3. Run the setup script

SSH in (**SSH** button in the console, or `gcloud compute ssh strides --zone=us-west1-b`), then:

```bash
curl -fsSL https://raw.githubusercontent.com/RichardJTorres/strides-ai/main/deploy/setup-vm.sh | bash
```

It adds 1 GB of swap and installs Docker and `cloudflared`. It also puts `docker-compose.yml`
and the update timer in place, and writes `/opt/strides/.env` with a generated `APP_PASSWORD`.
Then it stops so you can fill in the rest:

```bash
sudo nano /opt/strides/.env
```

Fill in `STRAVA_CLIENT_ID`, `STRAVA_CLIENT_SECRET`, `ANTHROPIC_API_KEY` (or another provider's key) and
`PUBLIC_URL=https://strides.<your-domain>`. Then run the same `curl ... | bash` line again. It
starts the app and the timer, and it waits for the health check.

## 4. Cloudflare Tunnel

1. Cloudflare dashboard → **Zero Trust** → **Networks** → **Tunnels** → **Create a tunnel** →
   *Cloudflared*. Name it `strides`.
2. Copy the `sudo cloudflared service install <token>` command it shows and run it on the VM.
3. Add a **public hostname**: `strides.<your-domain>`, service `HTTP`, URL `127.0.0.1:8000`.

`https://strides.<your-domain>` now reaches the app.

## 5. Cloudflare Access (optional second login)

**Zero Trust** → **Access** → **Applications** → **Add** → *Self-hosted*. Use the domain
`strides.<your-domain>` and a policy that allows only your email (one-time PIN). This adds a
second login in front of `APP_PASSWORD`. Strava's redirect comes back through your own signed-in
browser, so the callback needs no exception. If your Access session expires midway, sign in
again and reconnect.

## 6. Strava callback domain

At <https://www.strava.com/settings/api>, set **Authorization Callback Domain** to
`strides.<your-domain>`, with no `https://`. Then open the app, sign in with `APP_PASSWORD`, and
connect Strava from Settings.

## Day to day

- **Deploys:** merge to `main`. CI tests, builds and publishes, and the VM updates within 5 minutes.
- **Logs:** `cd /opt/strides && sudo docker compose logs -f`
- **Update now:** `sudo systemctl start strides-update.service`
- **Roll back:** in `/opt/strides/docker-compose.yml`, set `image:` to `...:sha-<commit>`, then
  run `sudo docker compose up -d`. While the tag is pinned, the timer only re-pulls that tag.
  Re-running the setup script keeps your compose file. To get a newer one from the repo, delete
  it first.
- **Back up:** copy `/opt/strides/data`, or take a disk snapshot in the console.
