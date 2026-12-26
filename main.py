"""Launch the Fern-DST Team Capabilities controller."""
from team_capabilities.runtime.controller import main

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("已退出。")
