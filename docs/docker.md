# 🐳 Docker Cleanup Guide

Use these commands to reset your environment or reclaim disk space.

## 1. The "Fresh Start" (Recommended)

This removes all stopped containers, unused networks, and dangling images/volumes.

```sh
docker system prune --volumes -f
```

## 2. The "Nuclear Option" (Deep Clean)

Deletes everything—including all images, active containers, and persistent data volumes.

### Stop all running containers first

```sh
docker stop $(docker ps -aq)
```

### Remove all containers, images, and volumes

```sh
docker system prune -a --volumes -f
```

## 3. Docker Compose Reset

If using docker-compose.yml, this shuts down the stack and wipes the specific images and volumes associated with it.

```sh
docker compose down --rmi all --volumes --remove-orphans
```

## 4. Individual Cleanup

```sh
# Containers
docker rm -f $(docker ps -aq)

# Images
docker rmi -f $(docker images -q)

# Volumes
docker volume rm $(docker volume ls -q)
```

## SonarQube MCP server

`.vscode/mcp.json` starts SonarSource's official MCP server image
(`sonarsource/sonarqube-mcp`) with `docker run`, so Docker must be reachable from
wherever VS Code runs the server. VS Code asks for a SonarQube Cloud **user** token
the first time it starts. See the
[SonarSource VS Code guide](https://docs.sonarsource.com/sonarqube-mcp-server/setup/quickstart-guides/vs-code).
