"""GitLab API 호출 오류."""


class GitLabError(Exception):
    """GitLab 호출 실패. code는 정해진 값만 쓰고(그 외는 GITLAB_REQUEST_FAILED), 응답 본문은 메시지에 넣지 않는다.
    reconcile에서는 code가 그대로 Notebook의 reasonCode가 된다"""
    CODES = {"GITLAB_NOT_CONFIGURED", "GITLAB_REQUEST_FAILED", "GITLAB_CONNECTION_FAILED",
             "GITLAB_GROUP_NOT_FOUND", "GITLAB_GROUP_CREATE_FAILED", "GITLAB_GROUP_PATH_MISMATCH",
             "GITLAB_NAMESPACE_NOT_CONFIGURED", "GITLAB_NAMESPACE_MISMATCH", "GITLAB_PROJECT_NOT_FOUND",
             "GITLAB_PROJECT_CREATE_FAILED", "GITLAB_PROJECT_PATH_MISMATCH", "GITLAB_CLONE_URL_MISMATCH",
             "GITLAB_TOKEN_POLICY_NOT_CONFIGURED", "GITLAB_TOKEN_LIST_INVALID",
             "GITLAB_TOKEN_CREATE_FAILED", "GITLAB_TOKEN_REVOKE_FAILED", "GITLAB_PROJECT_LIST_INVALID",
             "GITLAB_BRANCH_PROTECT_FAILED"}

    def __init__(self, code):
        self.code = code if code in self.CODES else "GITLAB_REQUEST_FAILED"
        super().__init__(self.code)
