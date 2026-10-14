from kubernetes.client.exceptions import ApiException
from app.core.config import config
from app.gitlab.client import GitLabClient, GitLabError, token_policy

ASKPASS = '''#!/bin/sh
case "$1" in
  *Username*) printf '%s\\n' oauth2 ;;
  *Password*) cat /git-auth/token ;;
  *) exit 1 ;;
esac
'''


def validate_secret(secret, row, project_id):
    labels = secret.metadata.labels or {}
    if labels.get("wlm-owner") != row.spec["ownerLabel"] or labels.get("wlm-notebook") != row.id or labels.get("gitlab-project") != str(project_id):
        raise ValueError("GIT_CREDENTIAL_ACCESS_DENIED")
    if not (secret.data or {}).get("token") or not (secret.data or {}).get("askpass"):
        raise ValueError("GIT_CREDENTIAL_INVALID")
    from datetime import date, datetime, timezone
    annotations = secret.metadata.annotations or {}
    token_id = annotations.get("gitlab-token-id", "")
    if not token_id.isdigit() or int(token_id) <= 0:
        raise ValueError("GIT_CREDENTIAL_INVALID")
    expiry = annotations.get("gitlab-token-expires-at", "")
    if not expiry or date.fromisoformat(expiry) <= datetime.now(timezone.utc).date():
        raise ValueError("GIT_CREDENTIAL_EXPIRED")


def provision(row, cluster, gitlab=None):
    git = row.spec.get("git") or {}
    if not git.get("projectName"):
        return
    # No Group/project/credential writes before an explicit token policy exists.
    level, days = token_policy(git.get("tokenAccessLevel"), git.get("tokenTtlDays"))
    api = gitlab or GitLabClient()
    group_path = git.get("groupPath") or git["projectPath"].rsplit("/", 1)[0]
    group = api.ensure_group(group_path, git.get("createGroupIfMissing", False))
    if not git.get("tenantId") and config.GITLAB_NAMESPACE_ID and config.GITLAB_NAMESPACE_ID != group["id"]:
        raise GitLabError("GITLAB_NAMESPACE_MISMATCH")
    project = api.ensure_project(git["projectPath"], git["createIfMissing"], namespace_id=group["id"],
                                 display_name=row.spec.get("displayName"))
    secret_name = git["credentialSecret"]
    try:
        secret = cluster.core.read_namespaced_secret(secret_name, row.namespace)
        validate_secret(secret, row, project["id"])
    except ApiException as e:
        if e.status != 404:
            raise
        api.revoke_named_tokens(project["id"], row.id)
        token = api.project_token(project["id"], row.id, access_level=level, ttl_days=days)
        try:
            cluster.core.create_namespaced_secret(row.namespace, {
                "apiVersion": "v1", "kind": "Secret", "type": "Opaque",
                "metadata": {"name": secret_name,
                    "labels": {"wlm-owner": row.spec["ownerLabel"], "wlm-notebook": row.id, "gitlab-project": str(project["id"])},
                    "annotations": {"gitlab-token-id": str(token["id"]), "gitlab-token-expires-at": token["expires_at"]}},
                "stringData": {"askpass": ASKPASS, "token": token["token"]}})
        except Exception:
            # Secret POST may have succeeded with a lost response. Never revoke
            # credentials already persisted in an owned, valid Secret.
            try:
                saved = cluster.core.read_namespaced_secret(secret_name, row.namespace)
                validate_secret(saved, row, project["id"])
            except ApiException as saved_error:
                if saved_error.status != 404:
                    # Unknown persistence outcome: keep the token recoverable by
                    # name until the Secret can be read, rather than revoke a
                    # possibly stored credential. Retry/delete will reconcile it.
                    raise
                api.revoke(project["id"], token["id"])
                raise
            except Exception:
                api.revoke(project["id"], token["id"])
                raise
            if (saved.metadata.annotations or {}).get("gitlab-token-id") != str(token["id"]):
                api.revoke(project["id"], token["id"])
    spec = dict(row.spec)
    spec["git"] = {**git, "projectId": project["id"]}
    row.spec = spec


def cleanup(row, cluster, gitlab=None):
    git = row.spec.get("git") or {}
    if not git.get("projectName"):
        return
    try:
        secret = cluster.core.read_namespaced_secret(git["credentialSecret"], row.namespace)
    except ApiException as e:
        if e.status == 404:
            api = gitlab or GitLabClient()
            project_id = git.get("projectId")
            if not project_id:
                try:
                    project_id = api.ensure_project(git["projectPath"], False)["id"]
                except GitLabError as error:
                    if error.code == "GITLAB_PROJECT_NOT_FOUND":
                        return
                    raise
            api.revoke_named_tokens(project_id, row.id)
            return
        raise
    labels = secret.metadata.labels or {}
    if labels.get("wlm-notebook") != row.id or labels.get("wlm-owner") != row.spec["ownerLabel"]:
        raise ValueError("GIT_CREDENTIAL_ACCESS_DENIED")
    token_id = (secret.metadata.annotations or {}).get("gitlab-token-id")
    project_id = labels.get("gitlab-project")
    if token_id and project_id:
        api = gitlab or GitLabClient()
        api.revoke(int(project_id), int(token_id))
        api.revoke_named_tokens(int(project_id), row.id)
    cluster.core.delete_namespaced_secret(git["credentialSecret"], row.namespace)
