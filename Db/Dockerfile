FROM postgres:17-alpine

RUN apk add --no-cache curl jq

COPY Db/jinvexa/init.sql /docker-entrypoint-initdb.d/01_jinvexa_init.sql
COPY Db/entrypoint.sh /usr/local/bin/jinvexa-db-entrypoint.sh
RUN sed -i 's/\r$//' /usr/local/bin/jinvexa-db-entrypoint.sh && chmod +x /usr/local/bin/jinvexa-db-entrypoint.sh

EXPOSE 5432

ENTRYPOINT ["/usr/local/bin/jinvexa-db-entrypoint.sh"]
CMD ["postgres"]
