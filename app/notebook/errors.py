class NotebookOperationError(Exception):
    """reconcile 중 규칙 위반으로 작업을 멈출 때 쓰는 오류. code는 그대로 Notebook의 reasonCode가 된다.
    (Kubernetes 호출 실패는 NotebookApiException, GitLab 실패는 GitLabError)"""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)
