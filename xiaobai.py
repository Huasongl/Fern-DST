"""Compatibility entry point for team_capabilities.runtime.controller."""
from team_capabilities.runtime.controller import main

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("已退出。")
