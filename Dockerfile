FROM public.ecr.aws/lambda/python:3.11

# 依存関係
COPY requirements.txt ${LAMBDA_TASK_ROOT}
RUN pip install -r requirements.txt

# 全ファイルをコピー
COPY . ${LAMBDA_TASK_ROOT}

# デフォルトのハンドラ
CMD [ "app.lambda_handler" ]
