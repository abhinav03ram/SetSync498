# Architecture

SwiftUI → URLSession → FastAPI on one EC2 instance → built-in sqlite3 and local assets on persistent EBS. No additional services. Caddy terminates HTTPS. Feature routers own business logic; shared models and schema are contracts. `/assets` is public static content: never place tokens or private user files there. Spotify credentials and AI provider key live in the environment; providers remain unimplemented. Auth uses scrypt salts and expiring HS256 JWTs. Set a random 32+ character secret before issuing tokens.
