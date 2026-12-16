"""Rejeita imagens com arquivos de instrumentação diferentes das fontes atuais."""
import hashlib
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILES = {
    'tcc_comparativo-batch-consumer:latest': ['batch_consumer.py', 'cronjob_executor.py', 'utils/latency_metrics.py', 'utils/observation_marker.py', 'utils/batch_shutdown.py', 'sensors/clock_context.py'],
    'tcc_comparativo-stream-consumer:latest': ['async_consumer_v2.py', 'utils/latency_metrics.py', 'utils/observation_marker.py', 'sensors/clock_context.py'],
    'tcc_comparativo-sensor-generator:latest': ['sensors/sensor_data_generator.py', 'sensors/clock_context.py', 'utils/run_ledger.py'],
}


def check_image(image, paths, run=subprocess.run):
    for path in paths:
        expected = hashlib.sha256((ROOT / path).read_bytes()).hexdigest()
        command = ['docker', 'run', '--rm', '--network', 'none', '--entrypoint', 'python', image,
                   '-c', 'import hashlib,sys; print(hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest())', '/app/' + path]
        result = run(command, check=True, capture_output=True, text=True)
        if result.stdout.strip() != expected:
            raise ValueError(f'Imagem {image} incompatível com {path}; reconstrua e atualize o manifesto')


def main():
    for image, paths in FILES.items():
        check_image(image, paths)
    print('Instrumentação das imagens verificada')


if __name__ == '__main__':
    main()
