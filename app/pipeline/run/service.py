from app.pipeline.run.schema import PipelineRunCreate


class PipelineRunService():
    def __init__(self):
        pass


    def create_run(run: PipelineRunCreate):
        pass
        # 1. DB create
        # DB 아이디 반환

        ##### 하위 작업 비동기 #####
        # 2. devops

        # 3. mlops_kfp

        # 4. mlops_serving