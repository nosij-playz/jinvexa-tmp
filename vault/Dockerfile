FROM hashicorp/vault:1.17

RUN apk add --no-cache curl jq sed

COPY vault/config/vault.hcl /vault/config/vault.hcl
COPY vault/entrypoint.sh /vault/entrypoint.sh

RUN sed -i 's/\r$//' /vault/entrypoint.sh && chmod +x /vault/entrypoint.sh

EXPOSE 8200

ENTRYPOINT ["/vault/entrypoint.sh"]
