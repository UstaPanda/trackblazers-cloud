FROM mcr.microsoft.com/azure-functions/python:4-python3.12

ENV AzureWebJobsScriptRoot=/home/site/wwwroot \
    AzureFunctionsJobHost__Logging__Console__IsEnabled=true \
    AzureWebJobsFeatureFlags=EnableWorkerIndexing

COPY requirements.txt /
RUN pip install --no-cache-dir -r /requirements.txt

COPY function_app.py analyzer.py host.json /home/site/wwwroot/
