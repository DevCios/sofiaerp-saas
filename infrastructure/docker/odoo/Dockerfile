FROM odoo:20.0

USER root
RUN apt-get update && \
    apt-get install -y --no-install-recommends python3-jwt python3-cryptography python3-pip && \
    pip3 install --no-cache-dir --break-system-packages curl_cffi mercadopago && \
    rm -rf /var/lib/apt/lists/*

# Contraseña maestra desde ODOO_MASTER_PASSWORD (ADR-016); delega en /entrypoint.sh de la imagen oficial
COPY sofia-entrypoint.sh /usr/local/bin/sofia-entrypoint.sh
RUN sed -i 's/\r$//' /usr/local/bin/sofia-entrypoint.sh && chmod 755 /usr/local/bin/sofia-entrypoint.sh

USER odoo
ENTRYPOINT ["/usr/local/bin/sofia-entrypoint.sh"]
CMD ["odoo"]
