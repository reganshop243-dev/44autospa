# Used by the online (Railway) server. The shop server only needs requirements.txt.
-r requirements.txt
gunicorn>=22.0
psycopg[binary]>=3.2
dj-database-url>=2.2
