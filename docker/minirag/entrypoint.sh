 #!/bin/sh
 set -e

 echo "Running database migrathion..."
 cd /app/models/db_schemes/minirag/
 alembic upgrade head
 cd /app
 exec uvicorn src.main:app --host 0.0.0.0 --port 5000