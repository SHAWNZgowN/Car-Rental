import os
import django
import sys
from docx import Document
from docx.shared import Pt
from docx.enum.text import WD_ALIGN_PARAGRAPH

# Setup Django environment
# Assuming this script is in 'scripts/' folder, so project root is one level up
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.development')
django.setup()

from django.apps import apps

def generate_data_dictionary():
    document = Document()
    
    # Title
    title = document.add_heading('Data Dictionary', 0)
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER

    # Define local apps to include
    LOCAL_APPS = ['users', 'rentals', 'bookings', 'admin_panel']
    
    for app_label in LOCAL_APPS:
        try:
            app_config = apps.get_app_config(app_label)
        except LookupError:
            print(f"Warning: App '{app_label}' not found. Skipping.")
            continue

        document.add_heading(f"App: {app_config.verbose_name}", level=1)
        
        models = app_config.get_models()
        for model in models:
            model_name = model.__name__
            document.add_heading(f"Table: {model_name}", level=2)
            
            # Create table
            table = document.add_table(rows=1, cols=4)
            table.style = 'Table Grid'
            
            # Header row
            hdr_cells = table.rows[0].cells
            hdr_cells[0].text = 'Field Name'
            hdr_cells[1].text = 'Data Type'
            hdr_cells[2].text = 'Constraints'
            hdr_cells[3].text = 'Description'
            
            # Make header bold
            for cell in hdr_cells:
                for paragraph in cell.paragraphs:
                    for run in paragraph.runs:
                        run.font.bold = True

            # Iterate through fields
            for field in model._meta.get_fields():
                if field.auto_created and not field.concrete:
                    continue # Skip reverse relations if desired, or keep them. usually data dictionaries focus on concrete fields + FKs

                row_cells = table.add_row().cells
                
                # Field Name
                row_cells[0].text = field.name
                
                # Data Type
                row_cells[1].text = field.get_internal_type()
                
                # Constraints
                constraints = []
                if field.primary_key:
                    constraints.append("PK")
                if field.unique:
                    constraints.append("Unique")
                if not field.null:
                    constraints.append("Not Null")
                else:
                    constraints.append("Nullable")
                    
                if hasattr(field, 'max_length') and field.max_length:
                    constraints.append(f"Max: {field.max_length}")
                
                if field.is_relation and field.related_model:
                    try:
                        rel_model_name = field.related_model.__name__
                        constraints.append(f"FK -> {rel_model_name}")
                    except AttributeError:
                        pass # GenericForeignKey or similar might not have simple related_model
                
                row_cells[2].text = ", ".join(constraints)
                
                # Description
                description = []
                if hasattr(field, 'verbose_name') and field.verbose_name:
                     # verbose_name is usually the field name lowercased if not set, so maybe only show if different or just show it.
                     # Actually standard django makes verbose_name from name if not provided.
                     # Let's use help_text as primary description source, and verbose_name as secondary.
                     pass

                if hasattr(field, 'help_text') and field.help_text:
                    description.append(str(field.help_text))
                
                # If choices exist, list them
                if field.choices:
                    choices_str = ", ".join([f"{k}: {v}" for k, v in field.choices])
                    description.append(f"Choices: {choices_str}")

                row_cells[3].text = "\n".join(description)

            document.add_paragraph() # Add space after table

    output_file = 'data_dictionary.docx'
    document.save(output_file)
    print(f"Successfully generated {output_file}")

if __name__ == "__main__":
    generate_data_dictionary()
