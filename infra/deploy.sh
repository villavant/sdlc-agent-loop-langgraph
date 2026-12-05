#!/usr/bin/env bash
# Despliegue del SDLC Agent Loop en Azure. Ver docs/despliegue-azure.md.
#
#   ./infra/deploy.sh check        valida herramientas, sesión, configuración y el Bicep
#   ./infra/deploy.sh entra-app    crea el App Registration de Entra ID con los roles (opcional)
#   ./infra/deploy.sh what-if      muestra qué cambiaría la infraestructura, sin aplicar
#   ./infra/deploy.sh provision    crea o actualiza la infraestructura (infra/main.bicep)
#   ./infra/deploy.sh secret NOMBRE   guarda un secreto en el Key Vault (pide el valor sin mostrarlo)
#   ./infra/deploy.sh deploy       construye la imagen en el ACR y la publica en la Web App
#   ./infra/deploy.sh migrate-db [base.db] [--assign-owner-me]
#                                  copia una base SQLite local a PostgreSQL (una vez)
#   ./infra/deploy.sh logs         sigue los logs del contenedor
#
# Requisitos: Azure CLI (az) con `az login`. No hace falta Docker local: la
# imagen se construye en Azure (az acr build), respetando .dockerignore (el .env
# local NO se sube).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CONFIG="${AZURE_ENV_FILE:-$ROOT/infra/azure.env}"
BICEP="$ROOT/infra/main.bicep"
IMAGE=sdlc-agent
DEPLOYMENT_NAME=sdlc-agent-infra

die() { echo "ERROR: $*" >&2; exit 1; }
info() { echo "==> $*"; }

load_config() {
  [[ -f "$CONFIG" ]] || die "falta $CONFIG: cp infra/azure.env.example infra/azure.env y completalo"
  set -a
  # shellcheck disable=SC1090
  source "$CONFIG"
  set +a
  : "${AZURE_RESOURCE_GROUP:?falta AZURE_RESOURCE_GROUP en $CONFIG}"
  if [[ -n "${AZURE_SUBSCRIPTION_ID:-}" ]]; then
    az account set --subscription "$AZURE_SUBSCRIPTION_ID"
  fi
}

require_az() {
  command -v az >/dev/null || die "falta Azure CLI: https://learn.microsoft.com/cli/azure/install-azure-cli"
  az account show >/dev/null 2>&1 || die "no hay sesión: corré 'az login'"
}

require_vars() {
  local missing=()
  for v in "$@"; do [[ -n "${!v:-}" ]] || missing+=("$v"); done
  (( ${#missing[@]} == 0 )) || die "faltan en $CONFIG: ${missing[*]}"
}

# "A=a,B=b" -> [{"env":"A","secret":"a"},{"env":"B","secret":"b"}]
secrets_json() {
  local out="" pair env secret
  IFS=',' read -ra pairs <<< "${KEYVAULT_SECRETS:-}"
  for pair in "${pairs[@]}"; do
    pair="${pair// /}"
    [[ -z "$pair" ]] && continue
    env="${pair%%=*}"; secret="${pair#*=}"
    [[ "$env" =~ ^[A-Z_][A-Z0-9_]*$ && "$secret" =~ ^[A-Za-z0-9-]+$ ]] || die "KEYVAULT_SECRETS mal formado: '$pair'"
    out+="${out:+,}{\"env\":\"$env\",\"secret\":\"$secret\"}"
  done
  echo "[$out]"
}

# Parámetros del Bicep, como archivo JSON temporal (evita problemas de comillas)
params_file() {
  local f tags extra tenant use_pg me_id="" me_name=""
  f="$(mktemp)"
  use_pg=true; [[ "${POSTGRES:-1}" == "1" ]] || use_pg=false
  # quien despliega queda como admin de PostgreSQL (para migrar datos con migrate-db)
  if [[ "$use_pg" == true && "${POSTGRES_ADMIN_ME:-1}" == "1" ]]; then
    me_id="$(az ad signed-in-user show --query id -o tsv 2>/dev/null || true)"
    me_name="$(az ad signed-in-user show --query userPrincipalName -o tsv 2>/dev/null || true)"
  fi
  tags="${TAGS_JSON:-}"; [[ -n "$tags" ]] || tags='{}'
  extra="${EXTRA_APP_SETTINGS_JSON:-}"; [[ -n "$extra" ]] || extra='{}'
  tenant="${ENTRA_TENANT_ID:-}"; [[ -n "$tenant" ]] || tenant="$(az account show --query tenantId -o tsv)"
  cat > "$f" <<EOF
{
  "\$schema": "https://schema.management.azure.com/schemas/2019-04-01/deploymentParameters.json#",
  "contentVersion": "1.0.0.0",
  "parameters": {
    "namePrefix": {"value": "${NAME_PREFIX:-sdlcagent}"},
    "environmentName": {"value": "${ENVIRONMENT:-dev}"},
    "location": {"value": "${AZURE_LOCATION}"},
    "tags": {"value": $tags},
    "appServiceSku": {"value": "${APP_SERVICE_SKU:-P1v3}"},
    "storageSku": {"value": "${STORAGE_SKU:-Standard_LRS}"},
    "imageTag": {"value": "$(current_image_tag)"},
    "foundryEndpoint": {"value": "${FOUNDRY_ENDPOINT}"},
    "foundryDeployment": {"value": "${FOUNDRY_DEPLOYMENT}"},
    "foundryApiVersion": {"value": "${FOUNDRY_API_VERSION:-}"},
    "foundryAccountName": {"value": "${FOUNDRY_ACCOUNT_NAME:-}"},
    "foundryResourceGroup": {"value": "${FOUNDRY_RESOURCE_GROUP:-}"},
    "entraClientId": {"value": "${ENTRA_CLIENT_ID}"},
    "entraTenantId": {"value": "$tenant"},
    "adminRole": {"value": "${ADMIN_ROLE:-SDLC.Admin}"},
    "maxConcurrentRuns": {"value": ${MAX_CONCURRENT_RUNS:-4}},
    "usePostgres": {"value": $use_pg},
    "postgresSku": {"value": "${POSTGRES_SKU:-Standard_B2s}"},
    "postgresTier": {"value": "${POSTGRES_TIER:-Burstable}"},
    "postgresDeployerObjectId": {"value": "$me_id"},
    "postgresDeployerName": {"value": "$me_name"},
    "keyVaultSecretSettings": {"value": $(existing_secrets_json)},
    "extraAppSettings": {"value": $extra}
  }
}
EOF
  echo "$f"
}

output() {
  az deployment group show -g "$AZURE_RESOURCE_GROUP" -n "$DEPLOYMENT_NAME" \
    --query "properties.outputs.$1.value" -o tsv 2>/dev/null || true
}

# Mantiene la imagen publicada al re-aprovisionar (si no, volvería a 'latest')
current_image_tag() {
  local app fx
  app="$(output webAppName)"
  if [[ -n "$app" ]]; then
    fx="$(az webapp config show -g "$AZURE_RESOURCE_GROUP" -n "$app" --query linuxFxVersion -o tsv 2>/dev/null || true)"
    [[ "$fx" == *":"* ]] && { echo "${fx##*:}"; return; }
  fi
  echo latest
}

# Solo los secretos que ya existen en el Key Vault (una referencia rota dejaría
# el texto '@Microsoft.KeyVault(...)' como valor de la variable).
existing_secrets_json() {
  local kv all filtered="" item secret
  kv="$(output keyVaultName)"
  all="$(secrets_json)"
  [[ "$all" == "[]" ]] && { echo "[]"; return; }
  if [[ -z "$kv" ]]; then
    echo "AVISO: el Key Vault todavía no existe; los secretos se agregan en el próximo provision" >&2
    echo "[]"; return
  fi
  IFS=',' read -ra pairs <<< "${KEYVAULT_SECRETS}"
  for item in "${pairs[@]}"; do
    item="${item// /}"; [[ -z "$item" ]] && continue
    secret="${item#*=}"
    if az keyvault secret show --vault-name "$kv" -n "$secret" --query id -o tsv >/dev/null 2>&1; then
      filtered+="${filtered:+,}{\"env\":\"${item%%=*}\",\"secret\":\"$secret\"}"
    else
      echo "AVISO: el secreto '$secret' no está en $kv: ${item%%=*} queda sin definir (cargalo con: deploy.sh secret $secret)" >&2
    fi
  done
  echo "[$filtered]"
}

cmd_check() {
  require_az
  load_config
  info "suscripción: $(az account show --query '[name, id]' -o tsv | tr '\t' ' ')"
  require_vars AZURE_LOCATION FOUNDRY_ENDPOINT FOUNDRY_DEPLOYMENT ENTRA_CLIENT_ID
  info "compilando $BICEP"
  az bicep build --file "$BICEP" --stdout >/dev/null
  info "todo listo para: ./infra/deploy.sh what-if   (o provision)"
}

cmd_entra_app() {
  require_az
  load_config
  local name="sdlc-agent-${ENVIRONMENT:-dev}" roles app_id
  roles="$(mktemp)"
  cat > "$roles" <<EOF
[
  {"allowedMemberTypes": ["User"], "description": "Ve todos los workspaces y corridas; cambia la configuración global.",
   "displayName": "SDLC Admin", "isEnabled": true, "value": "${ADMIN_ROLE:-SDLC.Admin}", "id": "$(uuidgen | tr 'A-Z' 'a-z')"},
  {"allowedMemberTypes": ["User"], "description": "Crea workspaces y lanza corridas.",
   "displayName": "SDLC User", "isEnabled": true, "value": "SDLC.User", "id": "$(uuidgen | tr 'A-Z' 'a-z')"}
]
EOF
  info "creando App Registration '$name' (single tenant, roles ${ADMIN_ROLE:-SDLC.Admin} y SDLC.User)"
  app_id="$(az ad app create --display-name "$name" --sign-in-audience AzureADMyOrg \
    --enable-id-token-issuance true --app-roles "@$roles" --query appId -o tsv)"
  az ad app update --id "$app_id" --identifier-uris "api://$app_id"
  az ad sp create --id "$app_id" >/dev/null 2>&1 || true
  # solo entran los usuarios o grupos asignados a la aplicación
  az ad sp update --id "$app_id" --set appRoleAssignmentRequired=true
  rm -f "$roles"
  info "listo. Poné en $CONFIG:  ENTRA_CLIENT_ID=$app_id"
  info "asigná usuarios/grupos a los roles en Entra ID > Enterprise applications > $name > Users and groups"
}

cmd_what_if() {
  require_az
  load_config
  require_vars AZURE_LOCATION FOUNDRY_ENDPOINT FOUNDRY_DEPLOYMENT ENTRA_CLIENT_ID
  az group create -n "$AZURE_RESOURCE_GROUP" -l "$AZURE_LOCATION" -o none
  local p; p="$(params_file)"
  az deployment group what-if -g "$AZURE_RESOURCE_GROUP" -n "$DEPLOYMENT_NAME" -f "$BICEP" -p "@$p"
  rm -f "$p"
}

cmd_provision() {
  require_az
  load_config
  require_vars AZURE_LOCATION FOUNDRY_ENDPOINT FOUNDRY_DEPLOYMENT ENTRA_CLIENT_ID
  info "resource group $AZURE_RESOURCE_GROUP en $AZURE_LOCATION"
  az group create -n "$AZURE_RESOURCE_GROUP" -l "$AZURE_LOCATION" --tags app=sdlc-agent-loop -o none
  local p; p="$(params_file)"
  info "desplegando infraestructura (varios minutos)"
  az deployment group create -g "$AZURE_RESOURCE_GROUP" -n "$DEPLOYMENT_NAME" -f "$BICEP" -p "@$p" -o none
  rm -f "$p"

  local kv url callback me
  kv="$(output keyVaultName)"; url="$(output webAppUrl)"; callback="$(output authCallbackUrl)"

  # quien despliega necesita escribir secretos en el Key Vault (RBAC)
  me="$(az ad signed-in-user show --query id -o tsv 2>/dev/null || true)"
  if [[ -n "$me" ]]; then
    az role assignment create --assignee-object-id "$me" --assignee-principal-type User \
      --role "Key Vault Secrets Officer" --scope "$(az keyvault show -n "$kv" --query id -o tsv)" -o none 2>/dev/null || true
  fi

  if [[ "${ENTRA_MANAGE_APP:-0}" == "1" ]]; then
    info "App Registration: Redirect URI $callback"
    local uris
    uris="$(az ad app show --id "$ENTRA_CLIENT_ID" --query 'web.redirectUris' -o tsv | tr '\n' ' ')"
    if [[ " $uris " != *" $callback "* ]]; then
      # shellcheck disable=SC2086
      az ad app update --id "$ENTRA_CLIENT_ID" --web-redirect-uris $uris "$callback"
    fi
    if ! az keyvault secret show --vault-name "$kv" -n entra-client-secret -o none 2>/dev/null; then
      info "generando client secret del App Registration y guardándolo en $kv"
      local secret
      secret="$(az ad app credential reset --id "$ENTRA_CLIENT_ID" --append --display-name "easyauth-${ENVIRONMENT:-dev}" \
        --years 1 --query password -o tsv)"
      sleep 20  # el rol de Key Vault recién asignado tarda en propagarse
      az keyvault secret set --vault-name "$kv" -n entra-client-secret --value "$secret" -o none
      unset secret
    fi
  else
    info "ENTRA_MANAGE_APP=0: pedí al equipo de identidad que agregue la Redirect URI $callback"
    info "y cargá el client secret con: ./infra/deploy.sh secret entra-client-secret"
  fi

  if [[ -z "${FOUNDRY_ACCOUNT_NAME:-}" ]]; then
    info "FOUNDRY_ACCOUNT_NAME vacío: asigná a la identidad $(output principalId) el rol"
    info "'Cognitive Services OpenAI User' sobre el recurso de Foundry"
  fi
  info "infraestructura lista: $url  (falta publicar la imagen: ./infra/deploy.sh deploy)"
}

cmd_secret() {
  local name="${1:-}"
  [[ "$name" =~ ^[A-Za-z0-9-]+$ ]] || die "uso: deploy.sh secret <nombre-del-secreto> (letras, números y guiones)"
  require_az
  load_config
  local kv value
  kv="$(output keyVaultName)"
  [[ -n "$kv" ]] || die "no hay Key Vault: corré primero ./infra/deploy.sh provision"
  read -r -s -p "valor de '$name' (no se muestra): " value; echo
  [[ -n "$value" ]] || die "valor vacío"
  az keyvault secret set --vault-name "$kv" -n "$name" --value "$value" -o none
  unset value
  info "guardado en $kv. Si es de una integración, agregalo a KEYVAULT_SECRETS y corré provision."
}

cmd_deploy() {
  require_az
  load_config
  local acr app tag
  acr="$(output acrName)"; app="$(output webAppName)"
  [[ -n "$acr" && -n "$app" ]] || die "no hay infraestructura: corré primero ./infra/deploy.sh provision"
  tag="$(date -u +%Y%m%d-%H%M%S)"
  info "construyendo $IMAGE:$tag en $acr (AGENT_CLIS=${AGENT_CLIS:-0})"
  az acr build --registry "$acr" --image "$IMAGE:$tag" --image "$IMAGE:latest" \
    --build-arg "AGENT_CLIS=${AGENT_CLIS:-0}" "$ROOT"
  info "publicando en $app"
  az webapp config container set -g "$AZURE_RESOURCE_GROUP" -n "$app" \
    --container-image-name "$(output acrLoginServer)/$IMAGE:$tag" -o none
  az webapp restart -g "$AZURE_RESOURCE_GROUP" -n "$app"
  info "publicado $IMAGE:$tag -> $(output webAppUrl)  (el primer arranque tarda unos minutos)"
}

cmd_migrate_db() {
  require_az
  load_config
  local sqlite="$ROOT/data/app.db" assign="" arg
  for arg in "$@"; do
    case "$arg" in
      --assign-owner-me) assign=1 ;;
      *) sqlite="$arg" ;;
    esac
  done
  [[ -f "$sqlite" ]] || die "no existe la base SQLite $sqlite"
  local server host dbname me_name me_id ip python rule=migrate-db-tmp
  server="$(output postgresServerName)"; host="$(output postgresHost)"; dbname="$(output postgresDatabase)"
  [[ -n "$server" ]] || die "no hay PostgreSQL (POSTGRES=0 o falta provision)"
  me_name="$(az ad signed-in-user show --query userPrincipalName -o tsv)"
  me_id="$(az ad signed-in-user show --query id -o tsv)"
  python="${PYTHON:-$ROOT/.venv/bin/python}"; [[ -x "$python" ]] || python=python3
  "$python" -c "import psycopg, psycopg_pool, azure.identity" 2>/dev/null \
    || die "faltan dependencias: $python -m pip install -r requirements-azure.txt"

  # abrir el firewall solo para esta IP mientras dura la migración
  ip="$(curl -fsS https://api.ipify.org)" || die "no se pudo averiguar tu IP pública"
  info "abriendo $server para $ip (temporal)"
  az postgres flexible-server firewall-rule create -g "$AZURE_RESOURCE_GROUP" -n "$server" -r "$rule" \
    --start-ip-address "$ip" --end-ip-address "$ip" -o none
  trap 'az postgres flexible-server firewall-rule delete -g "$AZURE_RESOURCE_GROUP" -n "$server" -r "$rule" --yes -o none; info "regla temporal del firewall borrada"' EXIT

  info "copiando $sqlite -> $host/$dbname como $me_name (Entra ID)"
  local extra=()
  [[ -n "$assign" ]] && extra=(--assign-owner "$me_id" --assign-owner-name "$me_name")
  DATABASE_URL="postgresql://${me_name}@${host}:5432/${dbname}?sslmode=require" PYTHONPATH="$ROOT/src" \
    "$python" -m sdlc_agent.storage.migrate_to_postgres --sqlite "$sqlite" ${extra[@]+"${extra[@]}"}
  info "listo. Copiá también artifacts/ y vault/ a Azure Files si querés ver los artefactos de esas corridas:"
  info "  az storage file upload-batch --account-name $(output storageAccountName) -d artifacts -s $ROOT/artifacts"
  info "  az storage file upload-batch --account-name $(output storageAccountName) -d vault -s $ROOT/vault"
}

cmd_logs() {
  require_az
  load_config
  az webapp log tail -g "$AZURE_RESOURCE_GROUP" -n "$(output webAppName)"
}

case "${1:-}" in
  check) cmd_check ;;
  entra-app) cmd_entra_app ;;
  what-if) cmd_what_if ;;
  provision) cmd_provision ;;
  secret) shift; cmd_secret "$@" ;;
  deploy) cmd_deploy ;;
  migrate-db) shift; cmd_migrate_db "$@" ;;
  logs) cmd_logs ;;
  *) sed -n '2,14p' "$0" | sed 's/^# \{0,1\}//'; exit 1 ;;
esac
