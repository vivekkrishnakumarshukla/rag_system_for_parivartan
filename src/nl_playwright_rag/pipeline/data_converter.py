from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml
from rich.console import Console

from ..parser.yaml_data import merge_yaml_data
from ..utils.fs import ensure_dir, read_jsonl, write_json

console = Console()


def convert_data(workspace: str | Path, output_dir: str | Path) -> dict[str, Any]:
    workspace = Path(workspace)
    output_dir = Path(output_dir)
    chunks = read_jsonl(workspace / "chunks.jsonl")
    if not chunks:
        raise FileNotFoundError("No chunks found. Run ingest first.")

    data = merge_yaml_data(chunks)
    test_data_dir = ensure_dir(output_dir / "test-data")
    ensure_dir(output_dir / "src" / "fixtures")

    yaml_path = test_data_dir / "testData.yaml"
    json_path = test_data_dir / "testData.json"
    yaml_path.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")
    write_json(json_path, data)
    write_fixture_ts(output_dir / "src" / "fixtures" / "testData.ts")

    console.print(f"[green]Data converted.[/green] {yaml_path} and {json_path}")
    return data


def write_fixture_ts(path: Path) -> None:
    path.write_text("""
import fs from 'fs';
import path from 'path';
import YAML from 'yaml';

export type TestData = Record<string, any>;

function loadYaml(): TestData {
  const candidates = [
    path.resolve(process.cwd(), 'test-data/testData.yaml'),
    path.resolve(__dirname, '../../test-data/testData.yaml'),
  ];

  const filePath = candidates.find((candidate) => fs.existsSync(candidate));
  if (!filePath) {
    throw new Error(`Unable to find test-data/testData.yaml. Checked: ${candidates.join(', ')}`);
  }

  const raw = fs.readFileSync(filePath, 'utf-8');
  return YAML.parse(raw) ?? {};
}

const cache = loadYaml();

export function getTestData<T = any>(dotPath?: string, fallback?: T): T {
  if (!dotPath) return cache as T;
  const parts = dotPath.split('.').filter(Boolean);
  let current: any = cache;
  for (const part of parts) {
    if (current && Object.prototype.hasOwnProperty.call(current, part)) {
      current = current[part];
    } else if (fallback !== undefined) {
      return fallback;
    } else {
      throw new Error(`Test data path not found: ${dotPath}`);
    }
  }
  return current as T;
}

export function getBaseUrl(): string {
  return process.env.BASE_URL || getTestData<string>('baseUrl', 'http://localhost:3000');
}
""".lstrip(), encoding="utf-8")
