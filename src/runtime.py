import onnxruntime as rt


def session(name, threads=1, gpu=False):
    opt = rt.SessionOptions()
    opt.intra_op_num_threads = threads
    opt.inter_op_num_threads = 1
    opt.enable_profiling = gpu
    provider = "CUDAExecutionProvider" if gpu else "CPUExecutionProvider"
    s = rt.InferenceSession(f"models/{name}.onnx", opt, providers=[provider])
    if provider not in s.get_providers():
        raise RuntimeError(provider)
    return s
