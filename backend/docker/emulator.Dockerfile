# AWS Emulator, per https://docs.aws.amazon.com/emulator/latest/userguide/getting-started-docker.html
# Apple silicon uses the aarch64 RPM; on Intel: make emulator-image ARCH=x86_64
FROM public.ecr.aws/amazonlinux/amazonlinux:2023-minimal
ARG ARCH=aarch64
ADD https://downloads.aws.com/aws-emulator/packages/aws-emulator/LTS/latest/aws-emulator-${ARCH}.rpm /tmp/aws-emulator.rpm
# The minimal image's dnf5 rejects local RPM paths ("No package matches"); rpm installs it (deps: glibc only).
RUN rpm -i /tmp/aws-emulator.rpm && rm /tmp/aws-emulator.rpm
ENV HOME=/home/emulator EMULATOR_BIND_ADDRESS=0.0.0.0 EMULATOR_TELEMETRY=off
ENTRYPOINT ["aws-emulator"]
