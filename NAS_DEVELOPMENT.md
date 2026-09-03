# NAS development environment

The NAS development stack is isolated from production.

- Production: `http://192.168.1.2:8002/`
- Development: `http://192.168.1.2:8003/`
- Development source: `/mnt/user/appdata/ai-news-dashboard-dev/source`
- Development data: `/mnt/user/appdata/ai-news-dashboard-dev/data`
- Development secrets: `/mnt/user/appdata/ai-news-dashboard-dev/secrets`
- Compose project: `/boot/config/plugins/compose.manager/projects/AI-News-Dashboard-Dev`

## Development workflow

Edit files in the NAS source directory over SSH, VS Code Remote-SSH, or another remote editor. The backend source is bind-mounted into Django's development server, and the frontend source is bind-mounted into Vite. Code changes should reload without rebuilding images.

```sh
cd /boot/config/plugins/compose.manager/projects/AI-News-Dashboard-Dev
docker compose ps
docker compose logs -f backend frontend
```

The development database and media tree start as a snapshot of production, but are independent afterward. Do not copy the development database back over production. Use the production Compose project on `:8002` only for deliberate promotion after tests and review.

## Lifecycle

```sh
# Start or apply a Compose change
docker compose up -d --build

# Stop only the development stack
docker compose down

# Validate the definition without changing containers
docker compose config --quiet
```

The development backend uses the same protected Pi Hermes/Codex bridge and dedicated bridge credential as production. Provider credentials remain on the Pi.
