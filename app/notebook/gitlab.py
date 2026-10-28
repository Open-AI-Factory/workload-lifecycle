from app.core.config import config
from app.gitlab.client import GitLabClient, GitLabError, token_policy
from app.notebook.errors import NotebookOperationError
from app.notebook.git_secret import (ASKPASS_KEY, GITLAB_PROJECT_LABEL, TOKEN_EXPIRES_AT_ANNOTATION,
                                     TOKEN_ID_ANNOTATION, TOKEN_KEY, GitCredentialSecret)
from app.notebook.labels import NOTEBOOK_LABEL

ASKPASS = '''#!/bin/sh
case "$1" in
  *Username*) printf '%s\\n' oauth2 ;;
  *Password*) cat /git-auth/token ;;
  *) exit 1 ;;
esac
'''


def validate_secret(secret: GitCredentialSecret, row, project_id: int) -> None:
    """이미 있는 Git Secret을 그대로 써도 되는지 확인. 이 Notebook·이 프로젝트 것이고, 토큰 정보가 온전하며 만료 전이어야 한다"""
    if not secret.is_owned_by(row.id):
        raise NotebookOperationError("GIT_CREDENTIAL_ACCESS_DENIED")
    if not secret.is_for_project(project_id):
        raise NotebookOperationError("GIT_CREDENTIAL_ACCESS_DENIED")
    if not secret.has_token:
        raise NotebookOperationError("GIT_CREDENTIAL_INVALID")
    if not secret.has_askpass:
        raise NotebookOperationError("GIT_CREDENTIAL_INVALID")
    if secret.token_id is None:
        raise NotebookOperationError("GIT_CREDENTIAL_INVALID")
    if secret.expires_at is None:
        raise NotebookOperationError("GIT_CREDENTIAL_INVALID")
    if secret.is_expired:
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
                    "labels": {NOTEBOOK_LABEL: row.id, GITLAB_PROJECT_LABEL: str(project["id"])},
                    "annotations": {TOKEN_ID_ANNOTATION: str(token["id"]), TOKEN_EXPIRES_AT_ANNOTATION: token["expires_at"]}},
                "stringData": {ASKPASS_KEY: ASKPASS, TOKEN_KEY: token["token"]}})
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
            if saved.token_id != token["id"]:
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
    if not secret.is_owned_by(row.id):
        raise NotebookOperationError("GIT_CREDENTIAL_ACCESS_DENIED")
    if secret.is_revocable:
        api = gitlab or GitLabClient()
        api.revoke(secret.project_id, secret.token_id)
        api.revoke_named_tokens(secret.project_id, row.id)
    client.delete_secret(row.namespace, git["credentialSecret"])
