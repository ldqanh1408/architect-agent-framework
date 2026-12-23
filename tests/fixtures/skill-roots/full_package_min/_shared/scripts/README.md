# Validators

Run `python check_skill_package.py <package_dir>` for package integrity; the skill id comes from the directory name. Run `python run_postflight.py <package_dir> <output_root> <state_file>` to validate generated artifacts and atomically persist `complete` only after success. Commands fail closed and are safe on paths containing spaces.
