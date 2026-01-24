import sys

# Read first 100 lines of app.py
with open('app.py', 'r', encoding='utf-8') as f:
    lines = []
    for i, line in enumerate(f):
        if i >= 100:
            break
        lines.append(line)
    
    print(''.join(lines))