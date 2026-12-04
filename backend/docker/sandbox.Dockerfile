# The agent's local code sandbox (run with --network none, read-only root, no capabilities).
# Keep the package set close to what AgentCore Code Interpreter ships, so code behaves the same in the cloud.
FROM python:3.12-slim
RUN pip install --no-cache-dir pandas==2.2.3 numpy==2.2.6 scikit-learn==1.6.1 altair==5.5.0 \
 && python -c "import pandas, sklearn, altair"
USER 65534:65534
WORKDIR /data
