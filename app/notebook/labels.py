"""WLM이 만든 쿠버네티스 리소스에 붙이는 라벨."""

# 값은 소유 Notebook ID. Notebook CR·Pod·PVC·Git Secret에 붙고, "WLM이 만든 리소스인지"를 이 라벨로 판단한다
NOTEBOOK_LABEL = "wlm-notebook"
