import os
from pxr import Usd
from pathlib import Path
from typing import Union



def read_file(fn: str) -> str:
    """Read the file content."""
    with open(fn, 'r') as f:
        return f.read()


def write_file(fn: str, content: str) -> None:
    """Write the file content."""
    with open(fn, 'w') as f:
        f.write(content)


def normalize_material_path(path: str) -> str:
    """Normalize material path to ensure it's under Materials directory."""
    path_parts = path.split("/")
    if "Materials" in path_parts:
        return path
    return f"./Materials/{path}"


def create_mdl_from_template(
    asset_path: str,
    template_content: str,
    material_name_placeholder: str = 'Material__43'
) -> None:
    """
    Create an MDL file from a template by replacing material name placeholder.
    
    Args:
        asset_path: Path where the MDL file will be created
        template_content: Template content with placeholder to be replaced
        material_name_placeholder: Placeholder string to be replaced with actual material name
    """
    fdir, fname = os.path.split(asset_path)
    os.makedirs(fdir, exist_ok=True)
    
    material_name = fname.split('.')[0] or 'Material'
    content = template_content.replace(material_name_placeholder, material_name)
    
    write_file(asset_path, content)


def is_asset_attribute(attr):
    return attr.GetTypeName() == "asset"

# TODO: Check
def parse_asset_path(attr_value):
    """
    解析asset属性值,提取路径信息
    
    Args:
        attr_value: asset属性值
        
    Returns:
        tuple: (是否有效, 路径部分列表) 或 (False, None)
    """
    str_value = str(attr_value)
    # print(str_value)
    if '@' in str_value and len(str_value) > 3:
        names = str_value.split("@")
        return True, names
    return False, None


def update_material_path_in_usd(
    attr: Usd.Attribute,
    base_path: str,
    current_path: str
) -> tuple[bool, str]:
    """Update material path in USD."""
    need_to_save = False
    normalized_path = normalize_material_path(current_path)
    
    if normalized_path != current_path:
        new_value = normalized_path
        full_path = os.path.join(base_path, new_value)
        
        if os.path.exists(full_path):
            print(f"[GRGenerator: Mdl Utils] Set new value {new_value} to {attr.GetName()}")
            attr.Set(new_value)
            need_to_save = True
        else:
            print(f"[GRGenerator: Mdl Utils] Cannot find {new_value} in {full_path}")
    
    return need_to_save, normalized_path




def handle_missing_or_invalid_mdl(asset_path, template_content, overwrite=True):
    """
    处理缺失或无效的MDL文件
    
    Args:
        asset_path: MDL文件路径
        template_content: MDL模板内容
        overwrite: 是否覆盖已存在但无效的文件
        
    Returns:
        bool: 是否创建或修复了文件
    """
    # 文件不存在,创建新文件
    if not os.path.exists(asset_path):
        print(f"[GRGenerator: Mdl Utils] Find missing file {asset_path}, creating...")
        create_mdl_from_template(asset_path, template_content)
        return True
    
    # 文件大小异常
    elif os.path.getsize(asset_path) < 1:
        if overwrite:
            print(f"[GRGenerator: Mdl Utils] Find wrong size file {asset_path} "
                  f"(size: {os.path.getsize(asset_path)}), overwriting...")
            create_mdl_from_template(asset_path, template_content)
            return True
        else:
            print(f"[GRGenerator: Mdl Utils] Find wrong size file {asset_path} "
                  f"(size: {os.path.getsize(asset_path)}), skipping (overwrite=False)")
            return False
    
    return False


def process_asset_attribute(attr, base_path, pbr_mdl_template, overwrite=True):
    """
    处理单个asset属性
    
    Args:
        attr: USD属性对象
        base_path: USD文件所在目录
        pbr_mdl_template: PBR MDL模板内容
        overwrite: 是否覆盖已存在的文件
        
    Returns:
        bool: 是否需要保存USD文件
    """
    attr_value = attr.Get()
    is_valid, names = parse_asset_path(attr_value)
    
    if not is_valid:
        return False
    
    # 跳过OmniPBR.mdl
    if names[1] == "OmniPBR.mdl":
        return False
    
    # 更新材质路径
    need_to_save, normalized_path = update_material_path_in_usd(attr, base_path, names[1])
    names[1] = normalized_path
    
    # 处理MDL文件
    asset_fn = os.path.abspath(os.path.join(base_path, names[1]))
    handle_missing_or_invalid_mdl(asset_fn, pbr_mdl_template, overwrite)
    
    return need_to_save


def get_all_asset_attributes(stage):
    """
    获取USD stage中所有的asset类型属性
    
    Args:
        stage: USD Stage对象
        
    Yields:
        USD属性对象
    """
    for prim in stage.TraverseAll():
        for attr in prim.GetAttributes():
            if is_asset_attribute(attr):
                yield attr


def fix_mdls(
    usd_path: Union[str, Path], 
    default_mdl_path: Union[str, Path], 
    overwrite: bool = True, 
    save_usd: bool = True
):
    """
    修复USD文件中的MDL材质引用
    
    Args:
        usd_path: USD文件路径
        default_mdl_path: 默认MDL模板文件路径
        overwrite: 是否覆盖已存在的MDL文件(默认True)。如果为False,则跳过已存在的文件
        save_usd: 是否保存修改后的USD文件(默认True)
    """
    usd_path = str(usd_path)    # The Stage.open() only accepts string path.
    base_path, base_name = os.path.split(usd_path)
    stage = Usd.Stage.Open(usd_path)
    pbr_mdl = read_file(default_mdl_path)
    need_to_save = False
    
    # 遍历所有asset属性并处理
    for attr in get_all_asset_attributes(stage):
        if process_asset_attribute(attr, base_path, pbr_mdl, overwrite):
            need_to_save = True
    
    # 保存USD文件
    if need_to_save and save_usd:
        print(f"[GRGenerator: Mdl Utils] Saving USD file {usd_path}")
        stage.Save()
    elif need_to_save and not save_usd:
        print(f"[GRGenerator: Mdl Utils] USD file has changes but not saved (save_usd=False)")



def _is_mdl_attribute(attr) -> bool:
    """Check if an attribute is related to MDL material."""
    return (
        attr.GetTypeName() == "asset" or 
        attr.GetName() == "info:mdl:sourceAsset:subIdentifier"
    )

def _set_mdl_attribute_to_default(
    attr, 
    default_mdl_path: Union[str, Path], 
    default_png_path: Union[str, Path],
):
    """Set the MDL attribute to the default MDL path and PNG path."""
    image_extensions = (".png", ".jpg", ".jpeg", ".tiff", ".tif", ".bmp", ".gif")
    if attr.GetTypeName() == "asset":
        is_valid, names = parse_asset_path(attr.Get())
        if is_valid:
            if names[1] != "OmniPBR.mdl":
                if names[1].endswith(".mdl"):
                    attr.Set(str(default_mdl_path))
                elif names[1].endswith(image_extensions):
                    # print(attr.GetName(), names[1])
                    attr.Set(str(default_png_path))
                else:
                    raise ValueError(f"Unknown file type: {names[1]}")
    elif attr.GetName() == "info:mdl:sourceAsset:subIdentifier":
        if "OmniPBR" not in attr.Get():
            attr.Set("WhiteMode")
    

def set_all_material_to_default(
    usd_stage: Usd.Stage,
    default_mdl_path: Union[str, Path],
    default_png_path: Union[str, Path],
):
    for prim in usd_stage.TraverseAll():
        attrs = prim.GetAttributes()
        for attr in attrs:
            if _is_mdl_attribute(attr):
                # print(prim.GetPath(), attr.Get())
                _set_mdl_attribute_to_default(attr, default_mdl_path, default_png_path)
                # print(f"After set {attr.GetName()}: {attr.Get()}")

    # !!!! CAN NOT SAVE THE USD






if __name__ == "__main__":
    test_path = "/path/to/your/scene.usd"
    default_mdl_path = "/path/to/your/assets/materials/default.mdl"
    default_png_path = "/path/to/your/assets/materials/default.png"
    set_all_material_to_default(Usd.Stage.Open(test_path), default_mdl_path, default_png_path)


