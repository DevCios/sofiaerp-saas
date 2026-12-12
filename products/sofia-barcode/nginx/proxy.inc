client_max_body_size 6m;
server_tokens off;

add_header X-Content-Type-Options "nosniff" always;
add_header X-Frame-Options "DENY" always;
add_header Referrer-Policy "same-origin" always;

location /api/v1/auth/ {
    limit_req zone=barcode_auth burst=10 nodelay;
    proxy_pass http://backend:8000;
    include /etc/nginx/headers.inc;
}

location /api/ {
    limit_req zone=barcode_api burst=40 nodelay;
    proxy_pass http://backend:8000;
    proxy_read_timeout 180s; # exportaciones grandes
    include /etc/nginx/headers.inc;
}

location / {
    proxy_pass http://frontend:3000;
    include /etc/nginx/headers.inc;
}
