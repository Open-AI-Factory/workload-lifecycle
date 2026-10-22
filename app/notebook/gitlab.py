from app.core.config import config
from app.gitlab.client import GitLabClient, GitLabError, token_policy
from app.notebook.errors import NotebookOperationError

ASKPASS = '''#!/bin/sh
case "$1" in
  *Username*) printf '%s\\n' oauth2 ;;
  *Password*) cat /git-auth/token ;;
  *) exit 1 ;;
esac
'''


def validate_secret(secret, row, project_id):
    labels = secret.metadata.labels or {}
    if labels.get("wlm-notebook") != row.id or labels.get("gitlab-project") != str(project_id):
        raise NotebookOperationError("GIT_CREDENTIAL_ACCESS_DENIED")
    if not (secret.data or {}).get("token") or not (secret.data or {}).get("askpass"):
        raise NotebookOperationError("GIT_CREDENTIAL_INVALID")
    from datetime import date, datetime, timezone
    annotations = secret.metadata.annotations or {}
    token_id = annotations.get("gitlab-token-id", "")
    if not token_id.isdigit() or int(token_id) <= 0:
        raise NotebookOperationError("GIT_CREDENTIAL_INVALID")
    try:
        expiry = date.fromisoformat(annotations.get("gitlab-token-expires-at", ""))
    except ValueError:
        raise NotebookOperationError("GIT_CREDENTIAL_INVALID") from None
    if expiry <= datetime.now(timezone.utc).date():
        raise NotebookOperationError("GIT_CREDENTIAL_EXPIRED")


def provision(row, client, gitlab=None):
    git = row.spec.get("git") or {}
    if not git.get("projectName"):
        return
    # No Group/project/credential writes before an explicit token policy exists.
    level, days = token_policy(git.get("tokenAccessLevel"), git.get("tokenTtlDays"))
    api = gitlab or GitLabClient()
    group_path = git.get("groupPath") or git["projectPath"].rsplit("/", 1)[0]
    group = api.ensure_group(group_path, git.get("createGroupIfMissing", False))
    if config.GITLAB_NAMESPACE_ID and config.GITLAB_NAMESPACE_ID != group["id"]:
        raise GitLabError("GITLAB_NAMESPACE_MISMATCH")
    project = api.ensure_project(git["projectPath"], git["createIfMissing"], namespace_id=group["id"],
                                 display_name=row.spec.get("displayName"))
    # 목록에서 선택한 저장소가 생성 요청 이후 이름 변경·이동돼 같은 경로가 다른 프로젝트를 가리키면 중단
    if git.get("projectId") and git["projectId"] != project["id"]:
        raise GitLabError("GITLAB_PROJECT_PATH_MISMATCH")
    if not git.get("ref"):
        git = {**git, "ref": project.get("default_branch") or "main"}
    if git.get("createIfMissing"):
        api.allow_developer_push(project["id"], git["ref"])
    secret_name = git["credentialSecret"]
    # read_secret: 없으면 None, 조회 자체가 실패하면 NotebookApiException
    secret = client.read_secret(row.namespace, secret_name)
    if secret is not None:
        validate_secret(secret, row, project["id"])
    else:
        api.revoke_named_tokens(project["id"], row.id)
        token = api.project_token(project["id"], row.id, access_level=level, ttl_days=days)
        try:
            client.create_secret(row.namespace, {
                "apiVersion": "v1", "kind": "Secret", "type": "Opaque",
                "metadata": {"name": secret_name,
                    "labels": {"wlm-notebook": row.id, "gitlab-project": str(project["id"])},
                    "annotations": {"gitlab-token-id": str(token["id"]), "gitlab-token-expires-at": token["expires_at"]}},
                "stringData": {"askpass": ASKPASS, "token": token["token"]}})
        except Exception:
            # Secret POST may have succeeded with a lost response. Never revoke
            # credentials already persisted in an owned, valid Secret.
            # 재조회가 실패하면(저장 여부를 알 수 없음) 토큰을 폐기하지 않고 그대로 올린다.
            # 이름으로 복구 가능하므로 다음 재시도/삭제 시 revoke_named_tokens가 정리한다.
            saved = client.read_secret(row.namespace, secret_name)
            if saved is None:
                api.revoke(project["id"], token["id"])
                raise
            try:
                validate_secret(saved, row, project["id"])
            except Exception:
                api.revoke(project["id"], token["id"])
                raise
            if (saved.metadata.annotations or {}).get("gitlab-token-id") != str(token["id"]):
                api.revoke(project["id"], token["id"])
    spec = dict(row.spec)
    spec["git"] = {**git, "projectId": project["id"]}
    row.spec = spec


def cleanup(row, client, gitlab=None):
    git = row.spec.get("git") or {}
    if not git.get("projectName"):
        return
    secret = client.read_secret(row.namespace, git["credentialSecret"])
    if secret is None:
        # Secret이 없으면 Notebook 이름으로 발급된 토큰을 찾아 폐기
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
    labels = secret.metadata.labels or {}
    if labels.get("wlm-notebook") != row.id:
        raise NotebookOperationError("GIT_CREDENTIAL_ACCESS_DENIED")
    token_id = (secret.metadata.annotations or {}).get("gitlab-token-id")
    project_id = labels.get("gitlab-project")
    if token_id and project_id:
        api = gitlab or GitLabClient()
        api.revoke(int(project_id), int(token_id))
        api.revoke_named_tokens(int(project_id), row.id)
    client.delete_secret(row.namespace, git["credentialSecret"])
