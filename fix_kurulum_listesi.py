import re

file_path = '/var/www/sis-teknik/templates/kurulum_listesi.html'

with open(file_path, 'r', encoding='utf-8') as f:
    content = f.read()

# Marker for the start of the section to remove
start_marker = 'const reportModal = null;'
# Marker for the end of the section (we want to keep the closing brackets prior to script end)
end_marker = '</script>'

if start_marker in content and end_marker in content:
    start_pos = content.find(start_marker)
    # We want to find the last occurrence of }); before </script>
    # Actually, relying on }); is risky if indentation varies.
    
    # Let's inspect the tail of the block again.
    # The block ends with:
    #     });
    #   });
    # </script>
    
    # One }); closes askiClearBtn
    # One }); closes DOMContentLoaded
    
    # We want to remove everything from 'const reportModal = null;' 
    # up to the point where only the closing for DOMContentLoaded remains.
    
    # The existing code has:
    # const reportModal = null;     <-- Keep this
    # const askiModal ...           <-- Start deleting here
    # ...
    #   });                         <-- Closing askiClearBtn (Delete)
    # });                           <-- Closing DOMContentLoaded (Keep)
    # </script>                     <-- Keep
    
    # So we want to replace everything from after 'const reportModal = null;'
    # until the last }); before </script>
    
    # Let's try a regex replace.
    # Remove everything between 'const reportModal = null;' and the LAST '});' before '</script>'
    
    # Regex:
    # (const reportModal = null;)([\s\S]*?)(\n\s*\}\);\s*\n\s*\}\);\s*</script>)
    # Replace with \1\n  });\n</script>
    
    # Wait, looking at tail output:
    #     });
    #   });
    # </script>
    
    pattern = r'(const reportModal = null;)([\s\S]*?)(\s*\}\);\s*\n\s*\}\);\s*</script>)'
    
    # If the pattern matches 2 }); at the end, it means we found the block.
    # We want to replace it so only one }); remains (the one for DOMContentLoaded) and the script tag.
    
    match = re.search(pattern, content)
    if match:
        print("Match found!")
        # \1 is 'const reportModal = null;'
        # We want to keep it.
        # We want to replace the middle part.
        # We want to keep one closing }); (lines up with DOMContentLoaded)
        # The matched group 3 includes TWO });. We want to keep only ONE.
        
        new_content = content[:match.end(1)] + '\n  });\n</script>' + content[match.end(3):]
        
        # But wait, group 3 has two });. If I replace match.group(3) I need to be careful.
        # Let's simple slice.
        
        with open(file_path, 'w', encoding='utf-8') as f:
            f.write(new_content)
        print("File updated successfully.")
    else:
        print("Pattern not found. Dumping last 500 chars for debug:")
        print(content[-500:])

else:
    print("Start/End markers not found")

