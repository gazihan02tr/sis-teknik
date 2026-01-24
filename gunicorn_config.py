# Gunicorn Configuration
import multiprocessing

bind = "127.0.0.1:8001"
workers = 3
worker_class = "sync"
timeout = 120  # AI yanıtları için uzun timeout
graceful_timeout = 120
keepalive = 5

# Logging
accesslog = "/var/www/sis-teknik/logs/gunicorn_access.log"
errorlog = "/var/www/sis-teknik/logs/gunicorn_error.log"
loglevel = "info"

# Security
umask = 0o007
