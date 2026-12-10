# The public image carries the arm64 TensorFold application and its notices.
FROM scratch
ARG ENGINE_REF
ARG RECIPE_REF
LABEL org.opencontainers.image.title="DeepSeek V4.1 Flash TensorFold for four DGX Spark systems" \
      org.opencontainers.image.description="TensorFold application files for local assembly on the NVIDIA PyTorch runtime" \
      org.opencontainers.image.source="https://github.com/OLIVER-XYP/dsv4.1-flash-on-spark" \
      org.opencontainers.image.authors="Yunpeng Xu (徐云鹏), Shenzhen Loop Area Institute" \
      org.opencontainers.image.licenses="Apache-2.0 AND MIT" \
      io.tensorfold.upstream.engine-ref="$ENGINE_REF" \
      io.tensorfold.upstream.recipe-ref="$RECIPE_REF"
COPY opt/tensorfold/ /opt/tensorfold/
