FROM gcc:13-bookworm
WORKDIR /workspace/project
COPY . .
RUN make clean && make app && make verify
CMD ["./app"]
