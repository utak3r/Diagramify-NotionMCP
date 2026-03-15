# Diagramify - Notion MCP client

![Tech Stack](https://img.shields.io/badge/Tech%20Stack-Python%20%7C%20MCP%20%7C%20Notion%20API%20%7C%20Gemini%20AI-blue)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)

Diagramify is a simple tool for Notion.
I'm often writing system descriptions etc. - this MCP client takes pages assigned to it
and creates a diagram describing what's in the text.
For this purpose, it's using **Gemini 2.5 Flash** and creates a [Mermaid](https://mermaid.live/) diagram, which is put
at the bottom of the page. It's timestamped, so if the page was changed, the diagram will be updated.

## How to run it

- Create an internal integration on [Notion Integrations](https://www.notion.so/profile/integrations/internal) page. 
- Assign some page(s) to your newly created integration in Notion UI.
- Create an `.env` file and fill the required info:
```bash
NOTION_TOKEN = "YOUR_NOTION_TOKEN"
SERVER_URL = "http://localhost:8000/sse"
GEMINI_API_KEY = "YOUR_GEMINI_API_KEY"
```

- Run `notion_server.py`. 
- Run `notion_client_local.py`.

## Automated way of running

Personally I'm using [PM2](https://pm2.io/) for this kind of tasks.
- Get PM2:
```bash
npm install pm2 -g
```
- Create your config:
```JavaScript
module.exports = {
    apps : [
    {
        name: "notion-server",
        script: "notion_server.py",
        interpreter: "./PythonEnv/python.exe",
        autorestart: true,
        watch: false,
        env: {
            NODE_ENV: "production",
            PYTHONIOENCODING: "utf-8",
            PYTHONUTF8: "1"
        }
    },
    {
        name: "notion-worker",
        script: "notion_client_local.py",
        interpreter: "./PythonEnv/python.exe",
        autorestart: true,
        restart_delay: 300000,
        watch: false,
        env: {
            NODE_ENV: "production",
            PYTHONIOENCODING: "utf-8",
            PYTHONUTF8: "1"
        }
    }
  ]
}
```
- Run it:
```bash
pm2 start ecosystem.config.js
```
