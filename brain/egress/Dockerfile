# deepvale-egress : proxy de sortie du brain (CONNECT vers une liste blanche d'hôtes, rien d'autre).
FROM python:3.13-alpine
RUN apk add --no-cache tzdata
RUN adduser -D -u 1002 egress
COPY proxy.py /app/proxy.py
COPY allow.txt /etc/egress/allow.txt
USER egress
ENV PYTHONUNBUFFERED=1
CMD ["python3", "/app/proxy.py"]
