package io.github.brocadebyte.edunexus.auth.service.impl;

import com.baomidou.mybatisplus.extension.service.impl.ServiceImpl;
import io.github.brocadebyte.edunexus.auth.domain.po.AccountRole;
import io.github.brocadebyte.edunexus.auth.mapper.AccountRoleMapper;
import io.github.brocadebyte.edunexus.auth.service.IAccountRoleService;
import org.springframework.stereotype.Service;

/**
 * <p>
 * 账户、角色关联表 服务实现类
 * </p>
 *
 * @author 虎哥
 * @since 2022-06-16
 */
@Service
public class AccountRoleServiceImpl extends ServiceImpl<AccountRoleMapper, AccountRole> implements IAccountRoleService {

}
