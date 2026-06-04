# Smart Hotel Operations Platform

An end-to-end, event-driven **microservices platform** for hotel operations — reservations, housekeeping, and real-time analytics — built to be scalable and reliable from the ground up.

> Built for CMPE 272 (Enterprise Software Platforms) at San José State University.

---

## Overview

The platform breaks hotel operations into independent services that communicate asynchronously through **Apache Kafka**, sit behind an **Nginx API gateway**, and surface live updates to a **React** dashboard via Server-Sent Events (SSE). An MCP-based AI chat assistant (powered by the Groq API) lets staff query operations in natural language.

## Architecture

```
                        ┌─────────────────┐
                        │  React Frontend │  (live dashboards via SSE)
                        └────────┬────────┘
                                 │
                        ┌────────▼────────┐
                        │  Nginx Gateway  │  (routing + SSE)
                        └────────┬────────┘
            ┌────────────────────┼────────────────────┐
            │                    │                    │
   ┌────────▼───────┐  ┌─────────▼────────┐  ┌────────▼────────┐
   │  Reservation   │  │   Housekeeping   │  │    Analytics    │
   │    Service     │  │     Service      │  │     Service     │
   │    (Flask)     │  │     (Flask)      │  │     (Flask)     │
   └────────┬───────┘  └─────────┬────────┘  └────────┬────────┘
            │                    │                    │
            └──────────┬─────────┴──────────┬─────────┘
                       │                    │
                ┌──────▼──────┐      ┌──────▼──────┐
                │  Apache     │      │ PostgreSQL  │
                │  Kafka      │      │  + MongoDB  │
                └─────────────┘      └─────────────┘

   ┌─────────────────────────────────────────────────┐
   │  smart-hotel-mcp — MCP server + AI chat (Groq)   │
   └─────────────────────────────────────────────────┘
```

## Tech Stack

| Layer | Technologies |
|-------|-------------|
| **Backend** | Python, Flask (REST microservices) |
| **Messaging** | Apache Kafka (event publishing & consumption) |
| **Gateway** | Nginx (routing, SSE streaming) |
| **Data** | PostgreSQL, MongoDB |
| **Frontend** | React.js, JavaScript, HTML/CSS |
| **AI** | MCP (Model Context Protocol), Groq API |
| **Infra** | Docker, Docker Compose |

## Services

- **reservation-service** — manages bookings and room reservations
- **housekeeping-service** — tracks room cleaning status and housekeeping queues
- **analytics-service** — aggregates live occupancy and operational metrics
- **smart-hotel-mcp** — MCP server and AI chat assistant (Groq) for natural-language operations queries
- **frontend** — React dashboard for reservations, housekeeping, and live analytics

## Key Features

- Event-driven communication between services via Kafka for high-throughput, asynchronous data flow
- Real-time occupancy dashboards using Server-Sent Events (SSE)
- Single Nginx API gateway routing requests across all microservices
- AI chat assistant for querying hotel operations in natural language
- Fully containerized — the entire stack spins up with one command

## Getting Started

### Prerequisites
- [Docker](https://www.docker.com/) and Docker Compose

### Run the platform
```bash
# Clone the repository
git clone https://github.com/snehak9721/smart-hotel-platform.git
cd smart-hotel-platform

# Start all services
docker compose up --build
```

Once running, the React dashboard is available in your browser (see `docker-compose.yml` for the mapped port), with requests routed through the Nginx gateway to the backend services.

> **Note:** The MCP AI chat service requires a Groq API key. Add it to the service's environment configuration before starting that container.


