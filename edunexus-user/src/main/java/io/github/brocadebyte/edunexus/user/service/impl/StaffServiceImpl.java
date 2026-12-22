package io.github.brocadebyte.edunexus.user.service.impl;

import com.baomidou.mybatisplus.extension.plugins.pagination.Page;
import io.github.brocadebyte.edunexus.api.cache.RoleCache;
import io.github.brocadebyte.edunexus.common.domain.dto.PageDTO;
import io.github.brocadebyte.edunexus.common.enums.UserType;
import io.github.brocadebyte.edunexus.common.utils.BeanUtils;
import io.github.brocadebyte.edunexus.user.domain.po.UserDetail;
import io.github.brocadebyte.edunexus.user.domain.query.UserPageQuery;
import io.github.brocadebyte.edunexus.user.domain.vo.StaffVO;
import io.github.brocadebyte.edunexus.user.service.IStaffService;
import io.github.brocadebyte.edunexus.user.service.IUserDetailService;
import lombok.RequiredArgsConstructor;
import org.springframework.stereotype.Service;

/**
 * <p>
 * 员工详情表 服务实现类
 * </p>
 *
 * @author 虎哥
 * @since 2022-07-12
 */
@Service
@RequiredArgsConstructor
public class StaffServiceImpl implements IStaffService {

    private final IUserDetailService detailService;
    private final RoleCache roleCache;
    @Override
    public PageDTO<StaffVO> queryStaffPage(UserPageQuery query) {
        // 1.搜索
        Page<UserDetail> p = detailService.queryUserDetailByPage(query, UserType.STAFF);
        // 2.处理vo
        return PageDTO.of(p, u -> {
            StaffVO v = BeanUtils.toBean(u, StaffVO.class);
            v.setRoleName(roleCache.getRoleName(u.getRoleId()));
            return v;
        });
    }
}
